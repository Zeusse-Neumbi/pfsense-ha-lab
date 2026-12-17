#!/usr/bin/env bash
# Evidence collector: publish ONE new run under results/raw/<run-id>/.
# Usage: HYPOTHESIS=.. OPERATOR=.. PFSENSE_VERSION=.. CONFIG_SHA256_FW1=<64-hex> \
#   CONFIG_SHA256_FW2=<64-hex> SNAPSHOT=.. [NOTES=..] [GIT_COMMIT=..] \
#   [FAULT=..] [CARP_PROFILE=..] \
#   collect_evidence.sh <E0X|M2> <run-id> <artifact> [artifact...]
# Contract: run-id must be new (existing file/dir/symlink refused). Artifacts
# are copied by basename to a private staging dir (0700, files 0600) on the
# same filesystem, validated require-present there, then published by an
# atomic exclusive (no-replace) rename. On failure staging is removed.
set -euo pipefail
umask 077

usage() {
  echo "usage: HYPOTHESIS=.. OPERATOR=.. PFSENSE_VERSION=.. CONFIG_SHA256_FW1=.. CONFIG_SHA256_FW2=.. SNAPSHOT=.. [FAULT=..] [CARP_PROFILE=..] collect_evidence.sh <E0X|M2> <run-id> <artifact> [artifact...]" >&2
}
[[ $# -ge 3 ]] || { usage; exit 1; }
EXP="$1"; RUN="$2"; shift 2
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RAW="$ROOT/results/raw"
DEST="$RAW/$RUN"

for var in HYPOTHESIS OPERATOR PFSENSE_VERSION CONFIG_SHA256_FW1 CONFIG_SHA256_FW2 SNAPSHOT; do
  [[ -n "${!var:-}" ]] || { echo "collect_evidence: required environment variable $var is unset or empty" >&2; exit 1; }
done
[[ "$EXP" =~ ^(E0[1-8]|M2)$ ]] || { echo "collect_evidence: experiment-id must be E01..E08 or M2, got $EXP" >&2; exit 1; }
if [[ "$RUN" =~ ^[0-9]{8}T[0-9]{6}Z-(e0[1-8]|m2)-r[0-9]{2}$ ]]; then
  RUN_CODE="${BASH_REMATCH[1]}"
else
  echo "collect_evidence: unsafe/invalid run-id $RUN (want YYYYMMDDTHHMMSSZ-e0X-rNN or YYYYMMDDTHHMMSSZ-m2-rNN)" >&2; exit 1
fi
if [[ "$RUN_CODE" == "m2" ]]; then RUN_EXP="M2"; else RUN_EXP="E${RUN_CODE:1}"; fi
[[ "$RUN_EXP" == "$EXP" ]] || { echo "collect_evidence: experiment $EXP does not match run-id $RUN" >&2; exit 1; }
for var in CONFIG_SHA256_FW1 CONFIG_SHA256_FW2; do
  [[ "${!var}" =~ ^[0-9a-f]{64}$ ]] || { echo "collect_evidence: $var must be a 64-char lowercase hex SHA-256" >&2; exit 1; }
done
if [[ -n "${GIT_COMMIT:-}" && ! "$GIT_COMMIT" =~ ^[0-9a-f]{7,40}$ ]]; then
  echo "collect_evidence: GIT_COMMIT must be 7-40 lowercase hex" >&2; exit 1
fi
refuse_existing() {
  if [[ -e "$DEST" || -L "$DEST" ]]; then
    echo "Refusing to overwrite existing run: $DEST" >&2; exit 1
  fi
  # Parent containment: refuse if the resolved parent lies inside an
  # existing run (run-id-named ancestor); symlinked elsewhere is allowed.
  local cur
  cur="$(realpath -m -- "$RAW")"
  while [[ "$cur" != "/" ]]; do
    if [[ "$(basename -- "$cur")" =~ ^[0-9]{8}T[0-9]{6}Z-(e0[1-8]|m2)-r[0-9]{2}$ ]]; then
      echo "Refusing to overwrite existing run: destination parent $RAW resolves inside existing run directory $cur" >&2; exit 1
    fi
    cur="$(dirname -- "$cur")"
  done
}
refuse_existing

# Stage beside the resolved destination parent (same filesystem as DEST
# even when results/raw is symlinked elsewhere), outside RAW itself.
STAGING_PARENT="$(dirname -- "$(realpath -m -- "$RAW")")"
mkdir -p "$STAGING_PARENT"
STAGING="$(mktemp -d "$STAGING_PARENT/.${RUN}.tmp-XXXXXX")"
chmod 0700 "$STAGING"
cleanup() {
  if [[ -n "${STAGING:-}" && -d "$STAGING" ]]; then rm -rf -- "$STAGING"; fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

python3 - "$ROOT" "$STAGING" "$EXP" "$RUN" "$@" <<'PY'
import hashlib, importlib.util, inspect, json, os, re, shutil, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path
root, staging, exp, run = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4]
def fail(msg):
    print(f"collect_evidence: {msg}", file=sys.stderr); sys.exit(1)
def hash_file(path):
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk); size += len(chunk)
    return digest.hexdigest(), size
def private_write(path, data_bytes=None, source=None):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "wb") as out:
        if source is not None:
            with source.open("rb") as src:
                shutil.copyfileobj(src, out, length=1024 * 1024)
        else:
            out.write(data_bytes)
git_commit = os.environ.get("GIT_COMMIT", "")
if not git_commit:
    try:
        git_commit = subprocess.check_output(
            ["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    except Exception as exc:
        fail(f"cannot determine git_commit ({exc}); set GIT_COMMIT")
if not re.fullmatch(r"[0-9a-f]{7,40}", git_commit):
    fail("git_commit must be 7-40 lowercase hex")
try:
    started = datetime.strptime(run[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
except ValueError:
    fail(f"run-id timestamp {run[:16]!r} is not a real UTC calendar time")
planned, seen = [], set()
for raw in sys.argv[5:]:
    candidate = Path(raw)
    if not candidate.is_absolute() and not candidate.exists() and (root / candidate).exists():
        candidate = root / candidate
    source = candidate.resolve()
    if not source.is_file():
        fail(f"artifact not found or not a file: {raw}")
    if source.name == "metadata.json":
        fail("an artifact named metadata.json would overwrite run metadata")
    if source.name in seen:
        fail(f"duplicate artifact basename: {source.name}")
    seen.add(source.name); planned.append(source)
# Hash the sources first: metadata is built only from bytes that exist.
artifacts = []
for source in planned:
    sha256, size = hash_file(source)
    artifacts.append({"path": source.name, "sha256": sha256, "bytes": size})
meta = {
    "run_id": run, "experiment_id": exp, "hypothesis": os.environ["HYPOTHESIS"],
    "started_utc": started.strftime("%Y-%m-%dT%H:%M:%SZ"),
    "operator": os.environ["OPERATOR"], "git_commit": git_commit,
    "snapshot": os.environ["SNAPSHOT"], "pfsense_version": os.environ["PFSENSE_VERSION"],
    "config_sha256": {"fw1": os.environ["CONFIG_SHA256_FW1"], "fw2": os.environ["CONFIG_SHA256_FW2"]},
    "notes": os.environ.get("NOTES", ""), "artifacts": artifacts,
}
for env_name, meta_key in (("FAULT", "fault"), ("CARP_PROFILE", "carp_profile")):
    value = os.environ.get(env_name, "").strip()
    if value:
        meta[meta_key] = value
spec = importlib.util.spec_from_file_location("check_evidence", root / "tools" / "check_evidence.py")
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
errors = module.validate_metadata(meta, run_dir_name=run)
if errors:
    fail("metadata would not validate: " + "; ".join(errors))
for source in planned:
    private_write(staging / source.name, source=source)
private_write(staging / "metadata.json", data_bytes=(json.dumps(meta, indent=2) + "\n").encode())

# Require-present on the staged copies (captures included): every declared
# artifact must be present with matching hash/size before publication.
errors = []
for artifact in artifacts:
    staged = staging / artifact["path"]
    if staged.is_symlink() or not staged.is_file():
        errors.append(f"artifacts[{artifact['path']}] missing in staging")
    elif hash_file(staged) != (artifact["sha256"], artifact["bytes"]):
        errors.append(f"artifacts[{artifact['path']}] hash/size mismatch in staging")
if not errors and "require_present_artifacts" in inspect.signature(module.validate_metadata).parameters:
    errors = module.validate_metadata(meta, run_dir_name=run, run_dir=staging, require_present_artifacts=True)
if errors:
    fail("staged run would not validate require-present: " + "; ".join(errors))
PY

refuse_existing
mkdir -p "$RAW"
refuse_existing
# Atomic exclusive publication: renameat2(RENAME_NOREPLACE) makes absence
# of DEST part of the commit itself (plain mv would nest staging inside it).
python3 - "$STAGING" "$DEST" <<'PY'
import ctypes, os, sys
src, dst = sys.argv[1], sys.argv[2]
def fail(msg):
    print(f"collect_evidence: {msg}", file=sys.stderr); sys.exit(1)
if src.endswith("/") or dst.endswith("/"):
    fail("staging and destination must not have a trailing slash")
if os.path.islink(src) or not os.path.isdir(src):
    fail(f"staging directory missing: {src}")
try:
    libc = ctypes.CDLL("libc.so.6", use_errno=True)
except OSError as exc:
    fail(f"cannot load libc for exclusive rename: {exc}")
AT_FDCWD, RENAME_NOREPLACE = -100, 1
ctypes.set_errno(0)
if not hasattr(libc, "renameat2"):  # glibc >= 2.28; fail closed, never fall back to mv
    fail("libc renameat2 unavailable; refusing unsafe publication")
fn = libc.renameat2
fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
fn.restype = ctypes.c_int
result = fn(AT_FDCWD, os.fsencode(src), AT_FDCWD, os.fsencode(dst), RENAME_NOREPLACE)
error = ctypes.get_errno()
if result != 0:
    if error == 17:  # EEXIST: destination appeared (race) or was pre-created
        fail(f"Refusing to overwrite existing run: {dst} (exclusive rename: {os.strerror(error)})")
    fail(f"exclusive publication rename failed for {dst}: {os.strerror(error)}")
# Confirm the commit landed at the canonical destination (not nested).
if os.path.lexists(src) or os.path.islink(dst) or not os.path.isdir(dst) \
        or not os.path.isfile(os.path.join(dst, "metadata.json")):
    fail(f"publication verification failed for {dst}")
PY
STAGING=""
echo "metadata written: $DEST/metadata.json"
