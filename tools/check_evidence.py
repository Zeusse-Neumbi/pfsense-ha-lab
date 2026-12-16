#!/usr/bin/env python3
"""Validate results/raw/<run-id>/metadata.json against the evidence contract.

The contract is results/metadata.schema.json (JSON Schema draft 2020-12).
This is a self-contained, stdlib-only implementation of that schema so the
check runs offline with no third-party packages: if the schema changes, this
validator must change with it (the unit tests pin the shared behaviour).

Rules enforced here:
  - every directory under results/raw/ is a run directory whose name equals
    the metadata run_id and matches the run-id pattern;
  - experiment_id (E01..E08) matches the experiment encoded in the run_id;
  - all required fields are present with the right types; config_sha256
    requires fw1/fw2 64-hex lowercase hashes; every artifact requires a
    path and a 64-hex sha256 (bytes, when present, is a non-negative int);
  - started_utc parses as a date-time (RFC 3339 offset hours 00-23,
    minutes 00-59; overflowing/unrepresentable dates are validation
    errors, not crashes);
  - when a run directory is known (validate_metadata_file/check_root),
    every declared artifact must be present and readable under it,
    except absent .pcap/.pcapng captures (case-insensitive suffix,
    gitignored), which are allowed with only their hash format checked;
  - additional properties are allowed (forward compatibility).

An empty store (only results/raw/.gitkeep) passes. Exit 1 on any failure.
"""
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW_DIRNAME = Path("results") / "raw"

RUN_ID_RE = re.compile(r"^[0-9]{8}T[0-9]{6}Z-e0[1-8]-r[0-9]{2}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
OFFSET_RE = re.compile(r"([+-])(\d{2}):(\d{2})$")
CAPTURE_SUFFIXES = (".pcap", ".pcapng")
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
# Plain string fields (type string in the schema). hypothesis needs length > 0.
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


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_datetime(value: str) -> bool:
    """True if value is an RFC 3339 date-time with offset HH 00-23/MM 00-59.

    Checked before parsing (fromisoformat rolls +02:60 to +03:00); dates
    overflowing UTC conversion are rejected cleanly, never raised.
    """
    text = value.strip()
    if not text:
        return False
    # calendar date must be valid (e.g. reject month 13) and a 'T' separator
    # must be present between date and time, per RFC 3339.
    if "T" not in text and "t" not in text and " " not in text:
        return False
    if not text.endswith(("Z", "z")):
        match = OFFSET_RE.search(text)
        if not match:
            return False
        if int(match.group(2)) > 23 or int(match.group(3)) > 59:
            return False
    candidate = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except (OverflowError, ValueError):
        return False
    if parsed.tzinfo is None:
        return False
    try:
        parsed.astimezone(timezone.utc)
    except (OverflowError, ValueError):
        return False
    return True


def _is_capture_path(path: str) -> bool:
    return path.lower().endswith(CAPTURE_SUFFIXES)


def _probe_artifact_readable(path: Path) -> None:
    """Open an artifact and read one byte; raises OSError if unreadable."""
    with path.open("rb") as handle:
        handle.read(1)


def _validate_artifact_files(artifacts: list, run_dir: Path, err) -> None:
    """Presence/readability under run_dir: absent fails unless a .pcap /
    .pcapng capture (case-insensitive); unreadable fails, never crashes."""
    for index, artifact in enumerate(artifacts):
        if not isinstance(artifact, dict):
            continue
        rel = artifact.get("path")
        if (
            not isinstance(rel, str)
            or not rel
            or Path(rel).is_absolute()
            or ".." in Path(rel).parts
        ):
            continue
        candidate = run_dir / rel
        where = f"artifacts[{index}]"
        try:
            candidate.stat()
        except FileNotFoundError:
            if not _is_capture_path(rel):
                err(
                    f"{where} file missing ({rel!r}); only .pcap/.pcapng "
                    "captures may be absent"
                )
            continue
        except (OSError, ValueError) as exc:  # ValueError: e.g. NUL byte in path
            err(f"{where} cannot be read ({rel!r}): {exc}")
            continue
        if not candidate.is_file():
            err(f"{where} cannot be read ({rel!r}): not a regular file")
            continue
        try:
            _probe_artifact_readable(candidate)
        except OSError as exc:
            err(f"{where} cannot be read ({rel!r}): {exc}")


def experiment_from_run_id(run_id: str) -> str | None:
    """Return 'E01'..'E08' encoded in a run_id, or None if unparseable."""
    match = re.search(r"-(e0[1-8])-r[0-9]{2}$", run_id)
    if not match:
        return None
    return match.group(1).upper()


def validate_metadata(
    data: object, run_dir_name: str | None = None, run_dir: Path | None = None
) -> list[str]:
    """Validate one parsed metadata object. Returns a list of errors.

    When run_dir is given, declared artifacts are additionally checked
    for presence/readability under it (see _validate_artifact_files).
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

    if isinstance(data.get("hypothesis"), str) and not data["hypothesis"].strip():
        err("field 'hypothesis' must be a non-empty string")

    run_id = data.get("run_id")
    if isinstance(run_id, str):
        if not RUN_ID_RE.match(run_id):
            err(
                "field 'run_id' must match "
                "^[0-9]{8}T[0-9]{6}Z-e0[1-8]-r[0-9]{2}$ "
                f"(e.g. 20261212T120000Z-e03-r01), got {run_id!r}"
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
    if isinstance(started, str) and not _parse_datetime(started):
        err(f"field 'started_utc' must be a date-time string, got {started!r}")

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
            for index, artifact in enumerate(artifacts):
                where = f"artifacts[{index}]"
                if not isinstance(artifact, dict):
                    err(f"{where} must be an object")
                    continue
                if "path" not in artifact:
                    err(f"{where} missing required 'path'")
                elif not isinstance(artifact["path"], str) or not artifact["path"]:
                    err(f"{where}.path must be a non-empty string")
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
                _validate_artifact_files(artifacts, run_dir, err)

    return errors


def validate_metadata_file(path: Path, run_dir_name: str | None = None) -> list[str]:
    """Validate one metadata.json file on disk."""
    name = run_dir_name or path.parent.name
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [f"{name}: cannot read metadata.json: {exc}"]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return [f"{name}: metadata.json is not valid JSON: {exc}"]
    return validate_metadata(data, run_dir_name=name, run_dir=path.parent)


def run_dirs(raw_dir: Path) -> list[Path]:
    if not raw_dir.is_dir():
        return []
    return sorted(p for p in raw_dir.iterdir() if p.is_dir())


def check_root(root: Path) -> tuple[list[str], int]:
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
        errors.extend(validate_metadata_file(metadata, run_dir_name=name))
    return errors, len(dirs)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    root = Path(args[0]).resolve() if args else ROOT
    errors, count = check_root(root)
    if errors:
        print("check-evidence: FAILED")
        for error in errors:
            print(f"  - {error}")
        return 1
    print(f"check-evidence: OK ({count} run(s) validated against metadata.schema.json)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
