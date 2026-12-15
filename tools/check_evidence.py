#!/usr/bin/env python3
"""Validate results/raw/<run-id>/metadata.json against the evidence contract.

The contract is results/metadata.schema.json (JSON Schema draft 2020-12).
This is a self-contained, stdlib-only implementation of that schema so the
check runs offline with no third-party packages: if the schema changes, this
validator must change with it (the unit tests pin the shared behaviour,
including a drift test against the schema constants).

Rules enforced here:
  - every directory under results/raw/ is a run directory whose name equals
    the metadata run_id and matches the run-id pattern;
  - the run-id timestamp is a real UTC calendar time and equals started_utc
    (strict RFC 3339, normalized to UTC: offsets are accepted, a space
    separator or invalid calendar date is not);
  - experiment_id (E01..E08) matches the experiment encoded in the run_id;
  - all required fields are present with the right types; operator,
    git_commit, snapshot and pfsense_version (and hypothesis) are non-empty;
    git_commit is 7-40 lowercase hex chars; config_sha256 requires fw1/fw2
    64-hex lowercase hashes; artifacts has at least one entry, each artifact
    requires a relative path (no absolute paths, no '..' segments, no
    duplicates) and a 64-hex sha256 (bytes, when present, is a non-negative
    int);
  - when an artifact file exists under the run directory (or is tracked in
    git), its actual SHA-256 (and bytes, when declared) must match the
    declared values — hashed by streaming in bounded chunks, never by
    loading a whole artifact (e.g. a large capture) into memory; an
    unreadable artifact file is an error. On-disk artifacts must be
    contained in the run directory: a symlinked artifact, or a path
    resolving outside the run (e.g. through a symlinked directory), is
    rejected without reading or disclosing the target's hash/size, so
    repository-supplied metadata cannot make the validator read files
    outside the evidence store. The same containment applies to
    metadata.json itself: a symlinked metadata file, or one resolving
    outside its run directory, is rejected without being read. Only
    absent .pcap/.pcapng captures
    (gitignored, absent from disk/git) are allowed with only their hash
    format checked — an absent non-capture
    artifact fails. The collector's publication validation opts into
    require-present mode instead: every artifact, captures included,
    must be present on disk with a matching hash/bytes, so a capture
    that vanished after staging cannot be published hash-only;
  - additional properties are allowed (forward compatibility).

An empty store (only results/raw/.gitkeep) passes. Exit 1 on any failure.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
RAW_DIRNAME = Path("results") / "raw"

RUN_ID_PATTERN = r"^[0-9]{8}T[0-9]{6}Z-e0[1-8]-r[0-9]{2}$"
RUN_ID_RE = re.compile(RUN_ID_PATTERN)
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
GIT_COMMIT_PATTERN = r"^[0-9a-f]{7,40}$"
GIT_COMMIT_RE = re.compile(GIT_COMMIT_PATTERN)
EXPERIMENTS = tuple(f"E{i:02d}" for i in range(1, 9))
REQUIRED_FIELDS = (
    "run_id",
    "experiment_id",
    "hypothesis",
    "started_utc",
    "operator",
    "git_commit",
    "snapshot",
    "pfsense_version",
    "config_sha256",
    "notes",
    "artifacts",
)
# Plain string fields (type string in the schema).
STRING_FIELDS = (
    "run_id",
    "hypothesis",
    "started_utc",
    "operator",
    "git_commit",
    "snapshot",
    "pfsense_version",
    "notes",
)
# String fields that must be non-empty (after stripping whitespace).
NON_EMPTY_STRING_FIELDS = (
    "hypothesis",
    "operator",
    "git_commit",
    "snapshot",
    "pfsense_version",
)

_RFC3339_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[Tt](\d{2}):(\d{2}):(\d{2})"
    r"(\.\d+)?([Zz]|[+-]\d{2}:[0-5]\d)$"
)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def parse_run_id_timestamp(run_id: str) -> datetime | None:
    """Parse the YYYYMMDDTHHMMSSZ prefix of a run_id as a real UTC time."""
    if not RUN_ID_RE.match(run_id):
        return None
    try:
        parsed = datetime.strptime(run_id[:16], "%Y%m%dT%H%M%SZ")
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc)


def _parse_rfc3339_utc(value: str) -> datetime | None:
    """Parse a strict RFC 3339 date-time, normalized to UTC, or None.

    Rejects a space separator, missing offset, and invalid calendar
    dates/times (month 13, Feb 30, hour 24, ...). No surrounding
    whitespace is tolerated.
    """
    match = _RFC3339_RE.match(value)
    if not match:
        return None
    candidate = value
    if candidate.endswith(("Z", "z")):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    # Reject impossible field values that fromisoformat might roll over
    # (defensive: the regex already constrains the shape).
    try:
        datetime(
            int(match.group(1)), int(match.group(2)), int(match.group(3)),
            int(match.group(4)), int(match.group(5)), int(match.group(6)),
        )
    except ValueError:
        return None
    try:
        return parsed.astimezone(timezone.utc)
    except (OverflowError, ValueError):
        return None


def _parse_datetime(value: str) -> bool:
    """True if value is a strict RFC 3339 date-time with an offset."""
    return _parse_rfc3339_utc(value) is not None


def experiment_from_run_id(run_id: str) -> str | None:
    """Return 'E01'..'E08' encoded in a run_id, or None if unparseable."""
    match = re.search(r"-(e0[1-8])-r[0-9]{2}$", run_id)
    if not match:
        return None
    return match.group(1).upper()


def _artifact_path_problem(path: str) -> str | None:
    """Return an error fragment if an artifact path is unsafe, else None."""
    if path.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:[\\/]", path):
        return "must be a relative path (absolute paths are forbidden)"
    parts = [seg for seg in re.split(r"[/\\]", path) if seg not in ("", ".")]
    if ".." in parts:
        return "must not contain '..' segments (path traversal is forbidden)"
    if PurePosixPath(path).is_absolute():
        return "must be a relative path (absolute paths are forbidden)"
    return None


# Artifacts (captures in particular) are hashed by streaming this many
# bytes at a time, so verification never depends on fitting a whole
# artifact in memory.
_STREAM_CHUNK_SIZE = 1024 * 1024


def _sha256_and_size_from_stream(stream) -> tuple[str, int]:
    """SHA-256 and byte count of a stream, read in bounded chunks."""
    digest = hashlib.sha256()
    size = 0
    for chunk in iter(lambda: stream.read(_STREAM_CHUNK_SIZE), b""):
        digest.update(chunk)
        size += len(chunk)
    return digest.hexdigest(), size


def _sha256_and_size_of_file(path: Path) -> tuple[str, int]:
    # O_NOFOLLOW where available: never hash through a final-component
    # symlink swapped in after the containment check (the caller also
    # rejects symlinks and resolves the path inside the run directory).
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb") as handle:
        return _sha256_and_size_from_stream(handle)


def _git_blob_sha256_and_size(
    run_dir: Path, rel_path: str
) -> tuple[str, int] | None:
    """(SHA-256, bytes) of a tracked/committed artifact from git, or None.

    Only used when the file is not on disk but is tracked/committed under
    the run directory, so a declared hash can still be verified. The blob
    is streamed from ``git show`` in bounded chunks rather than loaded
    whole into memory.
    """
    # Repository root is results/raw/<run-id>/metadata.json -> parents[3]
    # relative to the run dir is results/, parents[1] is the repo root.
    repo_root = run_dir.parent.parent.parent
    tracked = subprocess.run(
        ["git", "-C", str(repo_root), "ls-files", "--error-unmatch", "--", rel_path],
        capture_output=True,
        text=True,
        check=False,
    )
    committed = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--verify", "--quiet", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if tracked.returncode != 0 and committed.returncode != 0:
        return None
    # rel_path here is relative to the run dir; build the repo-relative path.
    try:
        run_rel = run_dir.relative_to(repo_root)
    except ValueError:
        return None
    repo_rel = (run_rel / rel_path).as_posix()
    try:
        proc = subprocess.Popen(
            ["git", "-C", str(repo_root), "show", f"HEAD:{repo_rel}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return None
    assert proc.stdout is not None
    try:
        result = _sha256_and_size_from_stream(proc.stdout)
    except OSError:
        proc.kill()
        proc.wait()
        return None
    finally:
        proc.stdout.close()
    if proc.wait() != 0:
        return None
    return result


def _verify_artifact_files(
    artifacts: list,
    run_dir: Path,
    err,
    require_present_artifacts: bool = False,
) -> None:
    """Verify sha256/bytes for artifacts present on disk (or tracked).

    In require-present mode (the evidence collector's publication
    check) an artifact absent from disk is always an error — the
    absent-capture allowance and the git-blob fallback do not apply,
    because the collector has just staged or holds the bytes it is
    about to publish.

    On-disk artifacts must stay inside the run directory: a symlinked
    artifact file, or a path whose resolved location escapes the run
    (e.g. through a symlinked intermediate directory), is rejected
    before anything is opened. The error never includes the target's
    computed digest or size, so checkout-supplied metadata cannot use
    validation output to probe files outside the evidence store.
    """
    run_root = run_dir.resolve()
    for index, artifact in enumerate(artifacts):
        if not isinstance(artifact, dict):
            continue
        rel = artifact.get("path")
        if not isinstance(rel, str) or not rel or _artifact_path_problem(rel):
            continue
        declared_sha = artifact.get("sha256")
        if not isinstance(declared_sha, str) or not HEX64_RE.match(declared_sha):
            continue
        candidate = run_dir / rel
        # Containment first, before opening anything: reject a symlinked
        # artifact file outright, and any path (e.g. via a symlinked
        # directory) resolving outside the run directory. Neither error
        # reports the target's digest or size.
        if candidate.is_symlink():
            err(
                f"artifacts[{index}] path is a symlink ({rel!r}); "
                "artifacts must be regular files inside the run directory"
            )
            continue
        try:
            candidate.resolve().relative_to(run_root)
        except ValueError:
            err(
                f"artifacts[{index}] path escapes the run directory ({rel!r})"
            )
            continue
        actual: tuple[str, int] | None = None
        if candidate.is_file():
            try:
                actual = _sha256_and_size_of_file(candidate)
            except OSError as exc:
                err(f"artifacts[{index}] cannot be read ({rel!r}): {exc}")
                continue
        elif require_present_artifacts:
            err(
                f"artifacts[{index}] file missing ({rel!r}); "
                "all artifacts must be present on disk in "
                "require-present mode"
            )
            continue
        else:
            actual = _git_blob_sha256_and_size(run_dir, rel)
            if actual is None:
                if not rel.lower().endswith((".pcap", ".pcapng")):
                    err(
                        f"artifacts[{index}] file missing ({rel!r}); "
                        "only gitignored captures may be absent"
                    )
                continue  # absent capture: format check only
        actual_sha, actual_size = actual
        where = f"artifacts[{index}]"
        if actual_sha != declared_sha:
            err(
                f"{where}.sha256 does not match the file on disk "
                f"({rel!r}: declared {declared_sha}, actual {actual_sha})"
            )
        if "bytes" in artifact and _is_int(artifact["bytes"]):
            if artifact["bytes"] != actual_size:
                err(
                    f"{where}.bytes does not match the file on disk "
                    f"({rel!r}: declared {artifact['bytes']}, "
                    f"actual {actual_size})"
                )


def validate_metadata(
    data: object,
    run_dir_name: str | None = None,
    run_dir: Path | None = None,
    require_present_artifacts: bool = False,
) -> list[str]:
    """Validate one parsed metadata object. Returns a list of errors.

    When run_dir is given, artifact files present under it are also
    hash-verified against their declared sha256/bytes. With
    require_present_artifacts, every artifact must additionally be
    present on disk (no absent-capture allowance, no git fallback).
    """
    label = run_dir_name or (data.get("run_id") if isinstance(data, dict) else None) or "<metadata>"
    errors: list[str] = []

    def err(message: str) -> None:
        errors.append(f"{label}: {message}")

    if not isinstance(data, dict):
        return [f"{label}: metadata must be a JSON object"]

    for field in REQUIRED_FIELDS:
        if field not in data:
            err(f"missing required field '{field}'")

    for field in STRING_FIELDS:
        if field in data and not isinstance(data[field], str):
            err(f"field '{field}' must be a string")

    for field in NON_EMPTY_STRING_FIELDS:
        value = data.get(field)
        if isinstance(value, str) and not value.strip():
            err(f"field '{field}' must be a non-empty string")

    run_id = data.get("run_id")
    run_ts: datetime | None = None
    if isinstance(run_id, str):
        if not RUN_ID_RE.match(run_id):
            err(
                "field 'run_id' must match "
                "^[0-9]{8}T[0-9]{6}Z-e0[1-8]-r[0-9]{2}$ "
                f"(e.g. 20261212T120000Z-e03-r01), got {run_id!r}"
            )
        else:
            run_ts = parse_run_id_timestamp(run_id)
            if run_ts is None:
                err(
                    "field 'run_id' timestamp must be a real UTC calendar "
                    f"time (YYYYMMDDTHHMMSSZ), got {run_id[:16]!r}"
                )
        if run_dir_name is not None and run_id != run_dir_name:
            err(f"directory name {run_dir_name!r} does not equal run_id {run_id!r}")

    experiment_id = data.get("experiment_id")
    if "experiment_id" in data:
        if not isinstance(experiment_id, str) or experiment_id not in EXPERIMENTS:
            err(f"field 'experiment_id' must be one of {', '.join(EXPERIMENTS)}")
        elif isinstance(run_id, str):
            expected = experiment_from_run_id(run_id)
            if expected is not None and experiment_id != expected:
                err(
                    f"experiment_id {experiment_id!r} does not match run_id "
                    f"(expected {expected!r} from {run_id!r})"
                )

    started = data.get("started_utc")
    if isinstance(started, str):
        started_dt = _parse_rfc3339_utc(started)
        if started_dt is None:
            err(
                "field 'started_utc' must be a strict RFC 3339 date-time "
                f"with offset (e.g. 2026-12-12T12:00:00Z), got {started!r}"
            )
        elif run_ts is not None and started_dt != run_ts:
            err(
                "field 'started_utc' must equal the run_id timestamp "
                f"(run_id {run_id!r} is {run_ts.strftime('%Y-%m-%dT%H:%M:%SZ')}, "
                f"started_utc normalized to UTC is "
                f"{started_dt.strftime('%Y-%m-%dT%H:%M:%SZ')})"
            )

    git_commit = data.get("git_commit")
    if isinstance(git_commit, str) and git_commit.strip():
        if not GIT_COMMIT_RE.fullmatch(git_commit):
            err("field 'git_commit' must be 7-40 lowercase hex characters")

    config = data.get("config_sha256")
    if "config_sha256" in data:
        if not isinstance(config, dict):
            err("field 'config_sha256' must be an object requiring 'fw1' and 'fw2'")
        else:
            for node in ("fw1", "fw2"):
                if node not in config:
                    err(f"config_sha256 missing required '{node}' hash")
                elif not isinstance(config[node], str) or not HEX64_RE.match(config[node]):
                    err(f"config_sha256.{node} must be a 64-char lowercase hex string")

    artifacts = data.get("artifacts")
    if "artifacts" in data:
        if not isinstance(artifacts, list):
            err("field 'artifacts' must be an array")
        else:
            if len(artifacts) < 1:
                err("field 'artifacts' must contain at least one artifact (minItems 1)")
            seen_paths: set[str] = set()
            for index, artifact in enumerate(artifacts):
                where = f"artifacts[{index}]"
                if not isinstance(artifact, dict):
                    err(f"{where} must be an object")
                    continue
                if "path" not in artifact:
                    err(f"{where} missing required 'path'")
                elif not isinstance(artifact["path"], str) or not artifact["path"]:
                    err(f"{where}.path must be a non-empty string")
                else:
                    problem = _artifact_path_problem(artifact["path"])
                    if problem:
                        err(f"{where}.path {problem}")
                    if artifact["path"] in seen_paths:
                        err(f"{where}.path is a duplicate artifact path {artifact['path']!r}")
                    seen_paths.add(artifact["path"])
                if "sha256" not in artifact:
                    err(f"{where} missing required 'sha256'")
                elif not isinstance(artifact["sha256"], str) or not HEX64_RE.match(
                    artifact["sha256"]
                ):
                    err(f"{where}.sha256 must be a 64-char lowercase hex string")
                if "bytes" in artifact and (
                    not _is_int(artifact["bytes"]) or artifact["bytes"] < 0
                ):
                    err(f"{where}.bytes must be a non-negative integer")
            if run_dir is not None:
                _verify_artifact_files(
                    artifacts,
                    run_dir,
                    err,
                    require_present_artifacts=require_present_artifacts,
                )

    return errors


def validate_metadata_file(
    path: Path,
    run_dir_name: str | None = None,
    require_present_artifacts: bool = False,
) -> list[str]:
    """Validate one metadata.json file on disk (including artifact hashes).

    metadata.json must be a regular file inside its run directory: a
    symlinked metadata file, or a path resolving outside the run (e.g.
    through a symlinked directory), is rejected before anything is read.
    """
    name = run_dir_name or path.parent.name
    run_dir = path.parent
    if path.is_symlink():
        return [
            f"{name}: metadata.json is a symlink; it must be a regular "
            "file inside the run directory"
        ]
    if run_dir.is_symlink():
        # The run directory itself (or the directory holding the file) is
        # a symlink: the metadata would be read from wherever it points,
        # outside the lexical run directory. (Only the final parent
        # component is checked, so symlinked ancestors above the run —
        # e.g. /tmp on some systems — remain fine.)
        return [f"{name}: metadata.json escapes the run directory"]
    try:
        path.resolve().relative_to(run_dir.resolve())
    except ValueError:
        return [f"{name}: metadata.json escapes the run directory"]
    try:
        # O_NOFOLLOW where available, so a symlink swapped in after the
        # checks above is never followed either.
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path, flags)
        with os.fdopen(fd, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as exc:
        return [f"{name}: cannot read metadata.json: {exc}"]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return [f"{name}: metadata.json is not valid JSON: {exc}"]
    return validate_metadata(
        data,
        run_dir_name=name,
        run_dir=path.parent,
        require_present_artifacts=require_present_artifacts,
    )


def run_dirs(raw_dir: Path) -> list[Path]:
    if not raw_dir.is_dir():
        return []
    return sorted(p for p in raw_dir.iterdir() if p.is_dir())


def check_root(
    root: Path, require_present_artifacts: bool = False
) -> tuple[list[str], int]:
    """Validate every run under <root>/results/raw. Returns (errors, run count)."""
    raw_dir = root / RAW_DIRNAME
    errors: list[str] = []
    if not raw_dir.is_dir():
        return [f"results/raw: directory missing (expected {raw_dir})"], 0

    dirs = run_dirs(raw_dir)
    for directory in dirs:
        name = directory.name
        if not RUN_ID_RE.match(name):
            errors.append(
                f"{name}: run directory name must match "
                "^[0-9]{8}T[0-9]{6}Z-e0[1-8]-r[0-9]{2}$ (e.g. 20261212T120000Z-e03-r01)"
            )
            continue
        metadata = directory / "metadata.json"
        if not metadata.is_file():
            errors.append(f"{name}: missing metadata.json")
            continue
        errors.extend(
            validate_metadata_file(
                metadata,
                run_dir_name=name,
                require_present_artifacts=require_present_artifacts,
            )
        )
    return errors, len(dirs)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="check-evidence",
        description=(
            "Validate results/raw runs against metadata.schema.json. "
            "By default (CI/checkout mode) gitignored .pcap/.pcapng "
            "captures absent from disk and git are checked for hash "
            "format only."
        ),
    )
    parser.add_argument(
        "--require-present-artifacts",
        action="store_true",
        help=(
            "require every artifact, captures included, to be present "
            "on disk with a matching hash/bytes (the evidence "
            "collector's publication mode)"
        ),
    )
    parser.add_argument("root", nargs="?", type=Path, default=ROOT)
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    root = args.root.resolve()
    errors, count = check_root(
        root, require_present_artifacts=args.require_present_artifacts
    )
    if errors:
        print("check-evidence: FAILED")
        for error in errors:
            print(f"  - {error}")
        return 1
    print(f"check-evidence: OK ({count} run(s) validated against metadata.schema.json)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
