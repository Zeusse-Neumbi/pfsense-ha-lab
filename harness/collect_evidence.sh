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
# Refuses to overwrite an existing run or artifact file, and refuses an
# artifact recorded as metadata.json. Metadata is validated against hashes
# computed from the source files before the run directory is touched, the
# run is staged in a unique temporary directory next to its destination,
# and published by an atomic rename (or, when the run directory already
# holds in-place artifacts, by exclusive file creation with metadata.json
# last). Staging is removed on failure, so a failed collection leaves no
# partial run and stays eligible for retry.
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
staging = Path(tempfile.mkdtemp(prefix=f".{run}.tmp-", dir=str(raw_dir)))
copied: list[Path] = []
wrote_metadata = False
published = False
try:
    for source, _dest, recorded in planned:
        staged = staging / recorded
        staged.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, staged)
    staged_meta = staging / "metadata.json"
    with staged_meta.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(meta, indent=2) + "\n")
    # Re-validate the staged copies (hashes/sizes against the planned meta).
    errors = module.validate_metadata(meta, run_dir_name=run, run_dir=staging)
    if errors:
        print("collect_evidence: staged metadata would not validate:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        sys.exit(1)
    if run_dir.exists():
        # The run directory already exists (in-place artifacts): publish
        # externally sourced copies exclusively, metadata.json last.
        if (run_dir / "metadata.json").exists():
            print(f"Refusing to overwrite existing run: {run_dir}", file=sys.stderr)
            sys.exit(1)
        for _source, dest, recorded in planned:
            if dest.resolve() == _source:
                continue  # already in place inside the run directory
            dest.parent.mkdir(parents=True, exist_ok=True)
            dst_handle = dest.open("xb")  # exclusive: never overwrite
            copied.append(dest)  # track before copying so partials roll back
            with (staging / recorded).open("rb") as src_handle, dst_handle:
                shutil.copyfileobj(src_handle, dst_handle)
        out = run_dir / "metadata.json"
        with out.open("x", encoding="utf-8") as handle:
            wrote_metadata = True
            handle.write(json.dumps(meta, indent=2) + "\n")
        published = True
    else:
        # Atomic publish: rename fails if a concurrent collector already
        # published a non-empty run directory for this run-id.
        if run_dir.exists():
            print(f"Refusing to overwrite existing run: {run_dir}", file=sys.stderr)
            sys.exit(1)
        os.rename(staging, run_dir)
        staging = None  # the staged path now is the run directory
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
        # run directory; a staged (unpublished) run is simply removed, so
        # the run-id stays eligible for a retry.
        for created in copied:
            created.unlink(missing_ok=True)
        if wrote_metadata:
            (run_dir / "metadata.json").unlink(missing_ok=True)
    if staging is not None:
        shutil.rmtree(staging, ignore_errors=True)

print(f"metadata written: {out}")
PY

python3 "$ROOT/tools/check_evidence.py" "$ROOT"
