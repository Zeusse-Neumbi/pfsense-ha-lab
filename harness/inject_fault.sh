#!/usr/bin/env bash
# Fault injector for experiments E02/E03/E05.
#
# SAFE BY DEFAULT: prints the planned action and changes nothing.
# Apply only from steady state, e.g.:
#   LAB_CONFIRM=YES ./inject_fault.sh --apply poweroff-fw1
#
# Environment overrides (mainly for tests):
#   VIRSH_URI      libvirt URI (default qemu:///system)
#   LAB_FW1        FW1 management address (default 10.10.20.252)
#   LAB_SSH_USER   SSH user for planned-fw1 (default admin)
set -euo pipefail

VIRSH_URI="${VIRSH_URI:-qemu:///system}"
LAB_FW1="${LAB_FW1:-10.10.20.252}"
LAB_SSH_USER="${LAB_SSH_USER:-admin}"

# FW1 MACs are pinned in infra/kvm/domain-fw1.xml (WAN, LAN, SYNC order).
FW_WAN_MAC="52:54:00:20:01:01"
FW_LAN_MAC="52:54:00:20:01:02"
FW_SYNC_MAC="52:54:00:20:01:03"

usage() {
  cat <<'EOF'
Usage: inject_fault.sh [--apply] <action>

SAFE BY DEFAULT: prints the planned action and changes nothing.
--apply requires LAB_CONFIRM=YES.

Actions:
  planned-fw1     enter persistent CARP maintenance mode on FW1 (via pfSsh)
  poweroff-fw1    virsh destroy fw1               (unplanned, E03/E04)
  fw1-lan-down    ip link set <fw1 LAN tap> down  (cable pull, E05)
  fw1-wan-down    ip link set <fw1 WAN tap> down
  fw1-sync-down   ip link set <fw1 SYNC tap> down
  fw1-up          reverse: virsh start fw1 and/or tap up
  help            show this message
EOF
}

APPLY=0
[[ "${1:-}" == "--apply" ]] && APPLY=1 && shift
ACTION="${1:-help}"
if (( $# > 1 )); then
  echo "inject_fault: unexpected extra arguments: ${*:2}" >&2
  usage >&2
  exit 2
fi

run() {
  if [[ "$APPLY" == "1" ]]; then
    printf '+ %s\n' "$*"
    "$@"
  else
    printf '[dry-run] %s\n' "$*"
  fi
}

if [[ "$APPLY" == "1" && "${LAB_CONFIRM:-}" != "YES" ]]; then
  echo "Refusing --apply without LAB_CONFIRM=YES" >&2
  exit 1
fi

# Map a FW1 NIC MAC to its host tap (vnetXX) via virsh domiflist, whose
# columns are: Interface Type Source Model MAC. Read-only, no root needed
# beyond whatever access the libvirt URI already grants.
tap_for_mac() {
  local mac="$1" out tap
  if ! out=$(virsh -c "$VIRSH_URI" domiflist fw1 2>/dev/null); then
    echo "inject_fault: cannot list fw1 interfaces via virsh (URI $VIRSH_URI)" >&2
    return 1
  fi
  tap=$(awk -v mac="$mac" 'tolower($NF) == tolower(mac) { print $1; exit }' <<<"$out")
  if [[ -z "$tap" || "$tap" == "-" ]]; then
    echo "inject_fault: no tap found for FW1 MAC $mac (is fw1 running?)" >&2
    return 1
  fi
  printf '%s\n' "$tap"
}

fw1_up() {
  local state mac tap
  local -a taps=()
  if ! state=$(virsh -c "$VIRSH_URI" domstate fw1 2>/dev/null); then
    echo "inject_fault: cannot read fw1 state via virsh (URI $VIRSH_URI)" >&2
    exit 1
  fi
  case "$state" in
    running) ;;
    "shut off") run virsh -c "$VIRSH_URI" start fw1 ;;
    *) echo "inject_fault: fw1 is '$state'; expected running or shut off" >&2; exit 1 ;;
  esac
  # Resolve every tap before touching any of them: fail closed, no partial change.
  for mac in "$FW_WAN_MAC" "$FW_LAN_MAC" "$FW_SYNC_MAC"; do
    tap=$(tap_for_mac "$mac") || exit 1
    taps+=("$tap")
  done
  for tap in "${taps[@]}"; do
    run ip link set "$tap" up
  done
}

case "$ACTION" in
  planned-fw1)
    run ssh -o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=yes \
      "$LAB_SSH_USER@$LAB_FW1" "/usr/local/sbin/pfSsh.php playback enablecarpmaint" ;;
  poweroff-fw1) run virsh -c "$VIRSH_URI" destroy fw1 ;;
  fw1-lan-down)
    tap=$(tap_for_mac "$FW_LAN_MAC") || exit 1
    run ip link set "$tap" down ;;
  fw1-wan-down)
    tap=$(tap_for_mac "$FW_WAN_MAC") || exit 1
    run ip link set "$tap" down ;;
  fw1-sync-down)
    tap=$(tap_for_mac "$FW_SYNC_MAC") || exit 1
    run ip link set "$tap" down ;;
  fw1-up) fw1_up ;;
  help|*) usage ;;
esac
