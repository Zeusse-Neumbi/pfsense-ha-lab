#!/usr/bin/env bash
# Evidence collector: creates results/raw/<run-id>/ with metadata.json skeleton.
# Usage: collect_evidence.sh <experiment-id> <run-id>
# Example: collect_evidence.sh E03 20261212T120000Z-e03-r01
# Scaffold: writes metadata only; ping/iperf/pcap collectors land in Phase 10.
set -euo pipefail

EXP="${1:?usage: collect_evidence.sh <E0X> <run-id>}"
RUN="${2:?usage: collect_evidence.sh <E0X> <run-id>}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DIR="$ROOT/results/raw/$RUN"
mkdir -p "$DIR"

if [[ -e "$DIR/metadata.json" ]]; then
  echo "Refusing to overwrite existing run: $DIR" >&2
  exit 1
fi

python3 - "$DIR/metadata.json" "$EXP" "$RUN" <<'PY'
import json, subprocess, sys
from datetime import datetime, timezone
out, exp, run = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    commit = subprocess.check_output(
        ["git", "-C", str(__import__("pathlib").Path(out).resolve().parents[3]),
         "rev-parse", "--short", "HEAD"], text=True).strip()
except Exception:
    commit = "unknown"
meta = {
    "run_id": run,
    "experiment_id": exp,
    "started_utc": datetime.now(timezone.utc).isoformat(),
    "git_commit": commit,
    "config_sha256": None,          # filled by collector in Phase 10 (never the config itself)
    "snapshot": "ha-working",
    "pfsense_version": None,        # filled in Phase 2
    "operator": "TBD",
    "notes": "",
}
open(out, "w").write(json.dumps(meta, indent=2) + "\n")
print(f"metadata written: {out}")
PY
