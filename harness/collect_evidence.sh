#!/usr/bin/env bash
# Evidence collector: creates results/raw/<run-id>/ with copies of the
# given artifacts and a schema-valid metadata.json.
#
# Usage:
#   HYPOTHESIS=H1 OPERATOR=<name> PFSENSE_VERSION=<version> \
#   CONFIG_SHA256_FW1=<64-hex> CONFIG_SHA256_FW2=<64-hex> \
#   SNAPSHOT=<snapshot> [NOTES=<text>] [GIT_COMMIT=<7-40 hex>] \
#   collect_evidence.sh <experiment-id> <run-id> <artifact> [artifact...]
#
# Additional artifact paths may also be supplied space-separated via
# ARTIFACT_PATHS (and the singular ARTIFACT_PATH). At least one artifact
# overall is required. started_utc is derived from the run-id timestamp
# (YYYYMMDDTHHMMSSZ), so the run-id must be the real UTC start time.
# Artifacts already inside the run directory are recorded in place;
# artifacts elsewhere are copied into the run directory by basename.
# Copies are created exclusively with owner-only (0600) permissions —
# never widened by the process umask or a world-readable source — in
# staging and in the live run directory alike, so the atomic rename
# publishes private copies too. No checkout-wide validation runs after
# publication (an unrelated invalid directory elsewhere must not fail a
# valid, already-published run); that scan is left to `make check`.
# Refuses to overwrite an existing run or artifact file, and refuses an
# artifact recorded as metadata.json. A per-run lock serializes collectors
# from artifact planning through publication and rollback, so a losing
# collector never removes artifacts another collector published. Metadata
# is validated against hashes computed from the source files before the
# run directory is touched, and the run is kept invisible to checkout
# readers (which accept an absent capture) until it is committed: a new
# run is staged in a unique temporary directory outside results/raw but
# on the same filesystem, validated there in require-present mode (every
# artifact, captures included, present with the staged hash/bytes), and
# published by the atomic rename itself — the rename is the commit point,
# with no validation or rollback after it, so metadata.json is never
# visible before validation has passed. When the run directory already
# holds in-place artifacts instead, external copies are created
# exclusively, the metadata is written to a hidden temporary file in the
# run directory, the live run is validated in require-present mode while
# metadata.json still does not exist, and only then is the temporary file
# atomically linked to metadata.json (the commit point; no rollback after
# the link). On failure before the commit point, staging, the hidden
# temporary metadata file, and copies made by this invocation are removed
# (pre-existing artifacts are preserved), so a failed collection leaves
# no partial run and stays eligible for retry.
set -euo pipefail

usage() {
  echo "usage: HYPOTHESIS=.. OPERATOR=.. PFSENSE_VERSION=.. CONFIG_SHA256_FW1=.. CONFIG_SHA256_FW2=.. SNAPSHOT=.. collect_evidence.sh <E0X> <run-id> <artifact> [artifact...]" >&2
}

if [[ $# -lt 2 ]]; then
  usage
  exit 1
fi

EXP="$1"
RUN="$2"
shift 2

for var in HYPOTHESIS OPERATOR PFSENSE_VERSION CONFIG_SHA256_FW1 CONFIG_SHA256_FW2 SNAPSHOT; do
  if [[ -z "${!var:-}" ]]; then
    echo "collect_evidence: required environment variable $var is unset or empty" >&2
    usage
    exit 1
  fi
done
NOTES="${NOTES:-}"

if ! [[ "$EXP" =~ ^E0[1-8]$ ]]; then
  echo "collect_evidence: experiment-id must be E01..E08, got $EXP" >&2
  exit 1
fi
if ! [[ "$RUN" =~ ^[0-9]{8}T[0-9]{6}Z-e0[1-8]-r[0-9]{2}$ ]]; then
  echo "collect_evidence: run-id must match YYYYMMDDTHHMMSSZ-e0X-rNN, got $RUN" >&2
  exit 1
fi
# run-id layout: 8 digits, T, 6 digits, Z, '-', eXX, ...
run_exp="E${RUN:18:2}"
if [[ "$run_exp" != "$EXP" ]]; then
  echo "collect_evidence: experiment $EXP does not match run-id $RUN (encodes $run_exp)" >&2
  exit 1
fi
for var in CONFIG_SHA256_FW1 CONFIG_SHA256_FW2; do
  if ! [[ "${!var}" =~ ^[0-9a-f]{64}$ ]]; then
    echo "collect_evidence: $var must be a 64-char lowercase hex SHA-256" >&2
    exit 1
  fi
done
if [[ -n "${GIT_COMMIT:-}" ]] && ! [[ "$GIT_COMMIT" =~ ^[0-9a-f]{7,40}$ ]]; then
  echo "collect_evidence: GIT_COMMIT must be 7-40 lowercase hex characters" >&2
  exit 1
fi

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DIR="$ROOT/results/raw/$RUN"

if [[ -e "$DIR/metadata.json" ]]; then
  echo "Refusing to overwrite existing run: $DIR" >&2
  exit 1
fi

python3 - "$ROOT" "$DIR" "$EXP" "$RUN" "$@" <<'PY'
import atexit
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

root = Path(sys.argv[1])
run_dir = Path(sys.argv[2])
exp = sys.argv[3]
run = sys.argv[4]
artifact_args = list(sys.argv[5:])
for env_name in ("ARTIFACT_PATHS", "ARTIFACT_PATH"):
    extra = os.environ.get(env_name, "").strip()
    if extra:
        artifact_args.extend(shlex.split(extra))
if not artifact_args:
    print("collect_evidence: at least one artifact path argument is required", file=sys.stderr)
    sys.exit(1)

# Per-run lock: serialize collectors for this run-id from artifact planning
# through publication and rollback. The lock file lives beside results/raw
# (never inside a run directory) and is held until interpreter exit
# (atexit), which runs after the publication finally-block rollback below,
# so a losing collector cannot delete artifacts another collector has
# published. After acquiring the lock, re-check that the path still names
# the inode we locked: if a previous holder unlinked it on release, retry
# with the new file instead of proceeding on an unlinked inode.
results_dir = run_dir.parent.parent
results_dir.mkdir(parents=True, exist_ok=True)
lock_path = results_dir / f".{run}.lock"
lock_fd = None
while lock_fd is None:
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        linked = os.stat(lock_path)
    except FileNotFoundError:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
        continue
    opened_stat = os.fstat(fd)
    if (linked.st_dev, linked.st_ino) == (opened_stat.st_dev, opened_stat.st_ino):
        lock_fd = fd
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _release_run_lock() -> None:
    global lock_fd
    if lock_fd is None:
        return
    fd = lock_fd
    lock_fd = None
    try:
        linked = os.stat(lock_path)
        opened_stat = os.fstat(fd)
        if (linked.st_dev, linked.st_ino) == (opened_stat.st_dev, opened_stat.st_ino):
            lock_path.unlink(missing_ok=True)
    except OSError:
        pass
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


atexit.register(_release_run_lock)

if run_dir.joinpath("metadata.json").exists():
    print(f"Refusing to overwrite existing run: {run_dir}", file=sys.stderr)
    sys.exit(1)

# git_commit: explicit override, else HEAD of this repository.
git_commit = os.environ.get("GIT_COMMIT", "").strip()
if not git_commit:
    try:
        git_commit = subprocess.check_output(
            ["git", "-C", str(root), "rev-parse", "HEAD"], text=True
        ).strip()
    except Exception as exc:
        print(f"collect_evidence: cannot determine git_commit ({exc}); set GIT_COMMIT", file=sys.stderr)
        sys.exit(1)
if not re.fullmatch(r"[0-9a-f]{7,40}", git_commit):
    print("collect_evidence: git_commit must be 7-40 lowercase hex characters", file=sys.stderr)
    sys.exit(1)

# started_utc derived from the run-id timestamp (real calendar time).
try:
    started_dt = datetime.strptime(run[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
except ValueError:
    print(f"collect_evidence: run-id timestamp {run[:16]!r} is not a real UTC calendar time", file=sys.stderr)
    sys.exit(1)
started_utc = started_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

run_dir_resolved = run_dir.resolve()


def resolve_artifact(raw: str) -> Path:
    candidate = Path(raw)
    if not candidate.is_absolute() and not candidate.exists():
        alt = root / candidate
        if alt.exists():
            candidate = alt
        else:
            alt_run = run_dir / candidate
            if alt_run.exists():
                candidate = alt_run
    return candidate


if run_dir.exists() and not run_dir.is_dir():
    print(f"collect_evidence: run destination exists and is not a directory: {run_dir}", file=sys.stderr)
    sys.exit(1)

planned: list[tuple[Path, Path, str]] = []  # (source, dest, recorded path)
seen_dest: set[Path] = set()
seen_recorded: set[str] = set()
for raw in artifact_args:
    source = resolve_artifact(raw)
    if not source.is_file():
        print(f"collect_evidence: artifact not found or not a file: {raw}", file=sys.stderr)
        sys.exit(1)
    source_resolved = source.resolve()
    try:
        inside = source_resolved.relative_to(run_dir_resolved)
        dest = source_resolved
        recorded = inside.as_posix()
    except ValueError:
        dest = run_dir / source_resolved.name
        recorded = source_resolved.name
    if recorded == "metadata.json":
        print("collect_evidence: an artifact recorded as metadata.json would overwrite the run metadata", file=sys.stderr)
        sys.exit(1)
    if recorded in seen_recorded or dest in seen_dest:
        print(f"collect_evidence: duplicate artifact destination: {recorded}", file=sys.stderr)
        sys.exit(1)
    seen_recorded.add(recorded)
    seen_dest.add(dest)
    if dest.resolve() != source_resolved and dest.exists():
        print(f"collect_evidence: refusing to overwrite existing file: {dest}", file=sys.stderr)
        sys.exit(1)
    planned.append((source_resolved, dest, recorded))


def hash_source(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
                size += len(chunk)
    except OSError as exc:
        print(f"collect_evidence: cannot read artifact {path}: {exc}", file=sys.stderr)
        sys.exit(1)
    return digest.hexdigest(), size


def private_exclusive_fd(path: Path) -> int:
    # Exclusive creation with a 0600 ceiling: the process umask can only
    # remove bits from the requested mode, so a copy of a private source
    # (e.g. a capture) never becomes group/other-readable (e.g. 0644
    # under a 022 umask) in staging or in the live run directory. The
    # fchmod pins exactly 0600 regardless.
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        os.fchmod(fd, 0o600)
    except BaseException:
        # Exclusive creation succeeded, so this call created the file:
        # close the descriptor and remove it before re-raising, so a
        # failed fchmod cannot leave an untracked file that blocks retry.
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return fd


# Hashes come from the source files; nothing has touched run_dir yet.
artifacts = []
for source, _dest, recorded in planned:
    sha256, size = hash_source(source)
    artifacts.append({"path": recorded, "sha256": sha256, "bytes": size})

meta = {
    "run_id": run,
    "experiment_id": exp,
    "hypothesis": os.environ["HYPOTHESIS"],
    "started_utc": started_utc,
    "operator": os.environ["OPERATOR"],
    "git_commit": git_commit,
    "snapshot": os.environ["SNAPSHOT"],
    "pfsense_version": os.environ["PFSENSE_VERSION"],
    "config_sha256": {
        "fw1": os.environ["CONFIG_SHA256_FW1"],
        "fw2": os.environ["CONFIG_SHA256_FW2"],
    },
    "notes": os.environ.get("NOTES", ""),
    "artifacts": artifacts,
}

# Validate the planned metadata (fields and source hashes) before touching
# run_dir, so a validation failure leaves the run eligible for retry.
spec = importlib.util.spec_from_file_location(
    "check_evidence", root / "tools" / "check_evidence.py"
)
module = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(module)
errors = module.validate_metadata(meta, run_dir_name=run, run_dir=None)
if errors:
    print("collect_evidence: metadata would not validate:", file=sys.stderr)
    for error in errors:
        print(f"  - {error}", file=sys.stderr)
    sys.exit(1)

raw_dir = run_dir.parent
raw_dir.mkdir(parents=True, exist_ok=True)
# Stage outside results/raw (in its parent directory, i.e. results/) but on
# the same filesystem, so the atomic rename below still works while a
# concurrent validation of results/raw never sees (and rejects) the
# temporary staging directory, and a failed collection stays retryable.
staging_parent = run_dir.parent.parent
staging_parent.mkdir(parents=True, exist_ok=True)
staging = Path(tempfile.mkdtemp(prefix=f".{run}.tmp-", dir=str(staging_parent)))
copied: list[Path] = []
# Hidden temporary metadata file created by this invocation inside a
# pre-existing run directory (in-place workflow); None once linked away
# or when the staged-rename workflow is used.
temp_meta: Path | None = None
renamed = False
published = False
try:
    for source, _dest, recorded in planned:
        staged = staging / recorded
        staged.parent.mkdir(parents=True, exist_ok=True)
        with source.open("rb") as src_handle, os.fdopen(
            private_exclusive_fd(staged), "wb"
        ) as dst_handle:
            shutil.copyfileobj(src_handle, dst_handle, length=1024 * 1024)
    staged_meta = staging / "metadata.json"
    with os.fdopen(private_exclusive_fd(staged_meta), "w", encoding="utf-8") as handle:
        handle.write(json.dumps(meta, indent=2) + "\n")
    # Re-validate the staged copies (hashes/sizes against the planned meta).
    # Require-present: the staged copies just made must all be on disk.
    errors = module.validate_metadata(
        meta, run_dir_name=run, run_dir=staging, require_present_artifacts=True
    )
    if errors:
        print("collect_evidence: staged metadata would not validate:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        sys.exit(1)
    if run_dir.exists():
        # The run directory already exists (in-place artifacts). Publish
        # externally sourced copies exclusively, but keep metadata.json
        # invisible to checkout readers until the live run has passed
        # require-present validation: the metadata goes to a hidden
        # temporary file in the run directory first and is linked into
        # place (the commit point) only after validation succeeds, with
        # no rollback after the link.
        if (run_dir / "metadata.json").exists():
            print(f"Refusing to overwrite existing run: {run_dir}", file=sys.stderr)
            sys.exit(1)
        for _source, dest, recorded in planned:
            if dest.resolve() == _source:
                continue  # already in place inside the run directory
            dest.parent.mkdir(parents=True, exist_ok=True)
            # Exclusive and owner-only (0600): never overwrite, and never
            # widen a private source's access via the process umask.
            dst_handle = os.fdopen(private_exclusive_fd(dest), "wb")
            copied.append(dest)  # track before copying so partials roll back
            with (staging / recorded).open("rb") as src_handle, dst_handle:
                shutil.copyfileobj(src_handle, dst_handle, length=1024 * 1024)
        # Hidden temporary metadata (exclusive, 0600 via mkstemp): a
        # checkout reader sees a run directory without metadata.json —
        # incomplete, never a falsely valid run — until the commit below.
        temp_fd, temp_meta_name = tempfile.mkstemp(
            prefix=".metadata.json.", suffix=".tmp", dir=str(run_dir)
        )
        temp_meta = Path(temp_meta_name)
        with os.fdopen(temp_fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(meta, indent=2) + "\n")
        # Validate the live run (in-place files may have changed or
        # vanished since their staged hashes were computed) inside the
        # rollback scope, before metadata.json exists. Require-present
        # mode: every artifact, captures included, must be on disk with
        # a matching hash — never publish a hash whose bytes are gone.
        # On failure the finally block removes the hidden temporary
        # metadata file and the copies made by this invocation only,
        # preserving pre-existing artifacts and leaving the run eligible
        # for retry; metadata.json was never published, so nothing a
        # checkout reader accepted needs retracting.
        errors = module.validate_metadata(
            meta, run_dir_name=run, run_dir=run_dir, require_present_artifacts=True
        )
        if errors:
            print("collect_evidence: live run would not validate:", file=sys.stderr)
            for error in errors:
                print(f"  - {error}", file=sys.stderr)
            sys.exit(1)
        out = run_dir / "metadata.json"
        # Commit point: atomically and exclusively publish the metadata
        # (link fails rather than overwriting if metadata.json appeared
        # despite the lock). No validation or rollback after this.
        os.link(temp_meta, out)
        published = True
        try:
            temp_meta.unlink(missing_ok=True)
            temp_meta = None
        except OSError:
            pass  # committed; the finally block retries best-effort
    else:
        # Atomic publish: the rename is the commit point. The staged run
        # (outside results/raw, invisible to checkout readers) has just
        # passed require-present validation above, and the rename fails
        # if a concurrent collector already published a non-empty run
        # directory for this run-id. No validation or rollback after the
        # rename: metadata.json becomes visible only as part of the
        # already-validated staged run.
        os.rename(staging, run_dir)
        staging = None  # the staged path now is the run directory
        renamed = True
        published = True
        out = run_dir / "metadata.json"
except SystemExit:
    raise
except FileExistsError as exc:
    print(f"collect_evidence: refusing to overwrite existing file: {exc.filename}", file=sys.stderr)
    sys.exit(1)
except OSError as exc:
    print(f"collect_evidence: failed to publish run {run}: {exc}", file=sys.stderr)
    sys.exit(1)
finally:
    if not published:
        # Roll back only files this invocation created in a pre-existing
        # run directory (external copies and the hidden temporary
        # metadata file); a staged (unpublished) run is simply removed,
        # so the run-id stays eligible for a retry. metadata.json is
        # never removed here: in the in-place workflow it exists only
        # after the commit link (published=True by then), and in the
        # rename workflow the rename itself is the validated commit.
        # The renamed branch covers only an interruption between the
        # rename and published=True; pre-existing artifacts in a
        # pre-existing run directory are never touched.
        for created in copied:
            created.unlink(missing_ok=True)
        if renamed:
            shutil.rmtree(run_dir, ignore_errors=True)
    if temp_meta is not None:
        try:
            temp_meta.unlink(missing_ok=True)
        except OSError:
            pass
    if staging is not None:
        shutil.rmtree(staging, ignore_errors=True)

print(f"metadata written: {out}")
PY

# Deliberately no checkout-wide validation after publication: this run's
# own require-present check already ran before publication was committed,
# and an unrelated invalid directory elsewhere in results/raw must not
# turn a successful collection into a failure. Checkout-wide validation
# remains `make check`'s job.
