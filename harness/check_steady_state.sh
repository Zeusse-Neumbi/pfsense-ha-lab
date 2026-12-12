#!/usr/bin/env bash
# Steady-state gate: run BEFORE any fault injection.
# Healthy = FW1 MASTER / FW2 BACKUP, pfsync Host IDs present both nodes,
# Kea HA online, 20s clean pings to the LAN VIP.
# Scaffold behaviour: reports missing tooling and exits 2 (not ready).
# Full implementation (Phase 7/10) queries the GUIs/SSH and ping history.
set -u

missing=0
for t in virsh docker; do
  command -v "$t" >/dev/null 2>&1 || { echo "MISSING tool: $t"; missing=1; }
done
if [[ "$missing" == "1" ]]; then
  echo "steady-state: NOT READY (tooling missing — scaffold phase)"
  exit 2
fi

echo "steady-state: implementation lands in Phase 7/10 (GUI/SSH assertions + ping window)"
exit 2
