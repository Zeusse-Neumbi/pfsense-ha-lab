#!/usr/bin/env bash
# Host bridges + macvlan shims for the pfSense HA lab.
#
# SAFE BY DEFAULT: without arguments this script only PRINTS what it would do
# (check mode). It modifies nothing.
#
# Apply (Phase 1 only, after review):
#   LAB_CONFIRM=YES sudo ./host-bridges.sh --apply
#
# Persistence (NetworkManager vs systemd-networkd) is decided in Phase 0 from
# the host inventory; this script creates the live state, and the chosen
# persistence mechanism is recorded in docs/*/00-host-inventory.md.
set -euo pipefail

APPLY=0
[[ "${1:-}" == "--apply" ]] && APPLY=1

run() {
  if [[ "$APPLY" == "1" ]]; then
    printf '+ %s\n' "$*"
    "$@"
  else
    printf '[check] %s\n' "$*"
  fi
}

if [[ "$APPLY" == "1" && "${LAB_CONFIRM:-}" != "YES" ]]; then
  echo "Refusing to apply without LAB_CONFIRM=YES" >&2
  exit 1
fi

# --- Bridges (no physical uplink; cloud egress goes through host NAT) ---
for br in br-lan br-sync br-cloud; do
  run ip link add name "$br" type bridge
  run ip link set "$br" up
done

# --- LAN shim: host management endpoint on the LAN segment (10.10.20.2) ---
run ip link add name lan-shim link br-lan type macvlan mode bridge
run ip addr add 10.10.20.2/24 dev lan-shim
run ip link set lan-shim up

# --- Cloud shim: WAN gateway for the lab (10.10.10.1), host NAT lives here ---
run ip link add name cloud-shim link br-cloud type macvlan mode bridge
run ip addr add 10.10.10.1/24 dev cloud-shim
run ip link set cloud-shim up

# --- br-sync intentionally gets NO host interface and NO address. ---

run sysctl -w net.ipv4.ip_forward=1

if [[ "$APPLY" == "1" ]]; then
  echo "Applied. Load NAT rules with: sudo nft -f cloud-nat.nft"
  echo "Verify: ip -br link; ip a show lan-shim cloud-shim; bridge fdb show br-lan"
else
  echo "Check mode only — nothing was changed. Re-run with --apply after review."
fi
