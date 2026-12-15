#!/usr/bin/env bash
# Fault injector for experiments E02/E03/E05.
#
# SAFE BY DEFAULT: prints the planned action and changes nothing.
# Apply only from steady state, e.g.:
#   LAB_CONFIRM=YES ./inject_fault.sh --apply poweroff-fw1
#
# Subcommands:
#   planned-fw1     enter persistent CARP maintenance mode on FW1 (via pfSsh)
#   poweroff-fw1    virsh destroy fw1            (unplanned, E03/E04)
#   fw1-lan-down    ip link set <fw1 LAN tap> down   (cable pull, E05)
#   fw1-wan-down    ip link set <fw1 WAN tap> down
#   fw1-sync-down   ip link set <fw1 SYNC tap> down
#   fw1-up          reverse: virsh start fw1 and/or tap up
set -euo pipefail

APPLY=0
[[ "${1:-}" == "--apply" ]] && APPLY=1 && shift
ACTION="${1:-help}"

run() {
  if [[ "$APPLY" == "1" ]]; then
    printf '+ %s\n' "$*"; "$@"
  else
    printf '[dry-run] %s\n' "$*"
  fi
}

if [[ "$APPLY" == "1" && "${LAB_CONFIRM:-}" != "YES" ]]; then
  echo "Refusing --apply without LAB_CONFIRM=YES" >&2; exit 1
fi

# Tap lookup: map FW NIC -> host tap via virsh domiflist MACs (Phase 10).
# FW MACs are pinned in infra/kvm/domain-fw*.xml.
tap_for_mac() {
  local mac="$1"
  ip -br link | awk '/tap/ {print $1}' | while read -r tap; do
    [[ "$(cat "/sys/class/net/$tap/address" 2>/dev/null)" == "$mac" ]] && echo "$tap" && return
  done
}

case "$ACTION" in
  planned-fw1)    run ssh admin@10.10.20.252 "/usr/local/sbin/pfSsh.php playback enablecarpmaint" ;;
  poweroff-fw1)   run virsh destroy fw1 ;;
  fw1-lan-down)   run ip link set "$(tap_for_mac 52:54:00:20:01:02)" down ;;
  fw1-wan-down)   run ip link set "$(tap_for_mac 52:54:00:20:01:01)" down ;;
  fw1-sync-down)  run ip link set "$(tap_for_mac 52:54:00:20:01:03)" down ;;
  fw1-up)
    run virsh start fw1
    for m in 52:54:00:20:01:01 52:54:00:20:01:02 52:54:00:20:01:03; do
      run ip link set "$(tap_for_mac "$m")" up
    done ;;
  help|*) sed -n '2,20p' "$0" ;;
esac
