#!/usr/bin/env bash
# Persistent host bridges + macvlan shims for the pfSense HA lab.
#
# NetworkManager is the persistence mechanism on this host (Ubuntu 24.04,
# NetworkManager 1.46; systemd-networkd is inactive). The connection
# profiles created here are saved by NetworkManager with autoconnect, so
# the bridges and shims come back after a reboot. Property names were
# verified offline against `nmcli connection add help` and the
# nm-settings(5) man page (bridge.stp, bridge.multicast-snooping,
# macvlan.parent / macvlan.mode / macvlan.tap, ipv4.method, ipv4.addresses).
#
# SAFE BY DEFAULT: without arguments this script only PRINTS what it would
# do (check mode, read-only `nmcli connection show` probes aside). It
# modifies nothing and does not require root.
#
# Apply (root only, normally via root-bootstrap.sh):
#   LAB_CONFIRM=YES sudo ./host-bridges.sh --apply
#
# No firewall/NAT rules are configured here; that is M2 (#13).
set -euo pipefail

SYSCTL_FILE="/etc/sysctl.d/99-pfsense-ha-lab.conf"
APPLY=0
VERIFY_FAILURES=0

usage() {
  cat <<'EOF'
Usage: host-bridges.sh [--apply | --help]

Without arguments: check mode. Prints the planned commands and changes
nothing (no root required).

--apply: apply for real. Requires root (EUID 0) and LAB_CONFIRM=YES.
  Normally invoked by root-bootstrap.sh, the single passwordless-sudo
  entrypoint. Creates/updates these persistent NetworkManager profiles
  (autoconnect yes) and activates them:
    lab-br-lan    bridge br-lan    (STP off, multicast snooping off,
                                   ipv4.method/ipv6.method disabled)
    lab-br-sync   bridge br-sync   (STP off, multicast snooping off,
                                   no host address, ever)
    lab-br-cloud  bridge br-cloud  (STP off, multicast snooping off,
                                   ipv4.method/ipv6.method disabled)
    lab-lan-shim  macvlan lan-shim on br-lan, mode bridge, 10.10.20.2/24
    lab-cloud-shim macvlan cloud-shim on br-cloud, mode bridge, 10.10.10.1/24
  Also persists net.ipv4.ip_forward=1 in /etc/sysctl.d/99-pfsense-ha-lab.conf
  and verifies the live state afterwards (non-zero exit on mismatch).
EOF
}

# run CMD...: execute in apply mode, only print (shell-quoted) in check mode.
run() {
  if [[ "$APPLY" == "1" ]]; then
    printf '+ '
  else
    printf '[check] '
  fi
  printf '%q ' "$@"
  printf '\n'
  if [[ "$APPLY" == "1" ]]; then
    "$@"
  fi
}

# Read-only probe: does a NetworkManager profile with this name exist?
connection_exists() {
  command -v nmcli >/dev/null 2>&1 || return 1
  nmcli connection show "$1" >/dev/null 2>&1
}

ensure_bridge() {
  local name="$1"
  local ifname="$2"
  if connection_exists "$name"; then
    run nmcli connection modify "$name" \
      connection.autoconnect yes \
      connection.interface-name "$ifname" \
      bridge.stp no \
      bridge.multicast-snooping no \
      ipv4.method disabled \
      ipv6.method disabled
  else
    run nmcli connection add type bridge \
      con-name "$name" \
      ifname "$ifname" \
      autoconnect yes \
      stp no \
      multicast-snooping no \
      ipv4.method disabled \
      ipv6.method disabled
  fi
  run nmcli connection up "$name"
}

ensure_macvlan() {
  local name="$1"
  local ifname="$2"
  local parent="$3"
  local address="$4"
  if connection_exists "$name"; then
    run nmcli connection modify "$name" \
      connection.autoconnect yes \
      connection.interface-name "$ifname" \
      macvlan.parent "$parent" \
      macvlan.mode bridge \
      macvlan.tap no \
      ipv4.method manual \
      ipv4.addresses "$address" \
      ipv6.method disabled
  else
    run nmcli connection add type macvlan \
      con-name "$name" \
      ifname "$ifname" \
      dev "$parent" \
      mode bridge \
      tap no \
      autoconnect yes \
      ipv4.method manual \
      ipv4.addresses "$address" \
      ipv6.method disabled
  fi
  run nmcli connection up "$name"
}

write_forwarding() {
  if [[ "$APPLY" == "1" ]]; then
    printf 'net.ipv4.ip_forward=1\n' > "$SYSCTL_FILE"
    chmod 0644 "$SYSCTL_FILE"
    printf 'Persisted forwarding in %s\n' "$SYSCTL_FILE"
  else
    printf '[check] write "net.ipv4.ip_forward=1" to %s (chmod 0644)\n' "$SYSCTL_FILE"
  fi
  run sysctl -w net.ipv4.ip_forward=1
}

fail_verify() {
  printf 'FAIL: %s\n' "$1" >&2
  VERIFY_FAILURES=$((VERIFY_FAILURES + 1))
}

verify_all() {
  VERIFY_FAILURES=0
  local dev value name entry
  local -a profiles=("lab-br-lan:br-lan" "lab-br-sync:br-sync" "lab-br-cloud:br-cloud" "lab-lan-shim:lan-shim" "lab-cloud-shim:cloud-shim")

  for dev in br-lan br-sync br-cloud; do
    if ! ip link show dev "$dev" >/dev/null 2>&1; then
      fail_verify "bridge $dev does not exist"
      continue
    fi
    value="$(cat "/sys/class/net/$dev/bridge/stp_state" 2>/dev/null || true)"
    if [[ "$value" != "0" ]]; then
      fail_verify "bridge $dev STP is not off (stp_state=$value)"
    fi
    value="$(cat "/sys/class/net/$dev/bridge/multicast_snooping" 2>/dev/null || true)"
    if [[ "$value" != "0" ]]; then
      fail_verify "bridge $dev multicast snooping is not off (multicast_snooping=$value)"
    fi
  done

  if ! ip -4 -br addr show dev lan-shim 2>/dev/null | grep -qF '10.10.20.2/24'; then
    fail_verify "lan-shim does not have 10.10.20.2/24"
  fi
  if ! ip -4 -br addr show dev cloud-shim 2>/dev/null | grep -qF '10.10.10.1/24'; then
    fail_verify "cloud-shim does not have 10.10.10.1/24"
  fi
  if ip -4 addr show dev br-sync 2>/dev/null | grep -q 'inet '; then
    fail_verify "br-sync must have no IPv4 address (no host interface ever)"
  fi

  for entry in "${profiles[@]}"; do
    name="${entry%%:*}"
    dev="${entry##*:}"
    value="$(nmcli -g connection.autoconnect connection show "$name" 2>/dev/null || true)"
    if [[ "$value" != "yes" ]]; then
      fail_verify "profile $name autoconnect is not yes (got: ${value:-missing})"
    fi
    if ! nmcli -t -f NAME,DEVICE connection show --active 2>/dev/null | grep -Fxq "${name}:${dev}"; then
      fail_verify "profile $name is not active on device $dev"
    fi
  done

  value="$(sysctl -n net.ipv4.ip_forward 2>/dev/null || true)"
  value="${value//[[:space:]]/}"
  if [[ "$value" != "1" ]]; then
    fail_verify "sysctl net.ipv4.ip_forward is not 1 (got: ${value:-missing})"
  fi
  if ! grep -Fxq 'net.ipv4.ip_forward=1' "$SYSCTL_FILE" 2>/dev/null; then
    fail_verify "persisted forwarding line missing in $SYSCTL_FILE"
  fi

  if [[ "$VERIFY_FAILURES" -ne 0 ]]; then
    printf 'Verification FAILED (%s check(s))\n' "$VERIFY_FAILURES" >&2
    return 1
  fi
  echo "Verification OK: bridges, shims, NM profiles and forwarding are as expected."
}

# --- Argument handling -------------------------------------------------------
if [[ $# -gt 1 ]]; then
  echo "error: too many arguments" >&2
  usage >&2
  exit 2
fi
case "${1:-}" in
  "")
    ;;
  --apply)
    APPLY=1
    ;;
  --help | -h)
    usage
    exit 0
    ;;
  *)
    printf 'error: unknown argument: %s\n' "$1" >&2
    usage >&2
    exit 2
    ;;
esac

if [[ "$APPLY" == "1" ]]; then
  if [[ "$EUID" -ne 0 ]]; then
    echo "Refusing to apply: must run as root (EUID 0). Use root-bootstrap.sh via sudo." >&2
    exit 1
  fi
  if [[ "${LAB_CONFIRM:-}" != "YES" ]]; then
    echo "Refusing to apply without LAB_CONFIRM=YES" >&2
    exit 1
  fi
  for cmd in nmcli ip sysctl; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
      echo "Refusing to apply: required command not found: $cmd" >&2
      exit 1
    fi
  done
fi

# --- Bridges (no physical uplink; cloud egress goes through host NAT) ---
# STP off avoids port-blocking delays; multicast snooping off ensures CARP
# multicast (224.0.0.18) and pfsync multicast are never filtered.
ensure_bridge lab-br-lan br-lan
ensure_bridge lab-br-sync br-sync
ensure_bridge lab-br-cloud br-cloud

# --- LAN shim: host management endpoint on the LAN segment (10.10.20.2) ---
ensure_macvlan lab-lan-shim lan-shim br-lan 10.10.20.2/24

# --- Cloud shim: WAN gateway for the lab (10.10.10.1); host NAT lives here ---
ensure_macvlan lab-cloud-shim cloud-shim br-cloud 10.10.10.1/24

# --- br-sync intentionally gets NO host interface and NO address. ---

write_forwarding

if [[ "$APPLY" == "1" ]]; then
  verify_all || exit 1
  echo "Applied persistent NetworkManager profiles (autoconnect) for br-lan, br-sync, br-cloud, lan-shim, cloud-shim."
  echo "No firewall/NAT rules were configured here; that is M2 (#13)."
  echo "Verify any time with: ip -br link; ip -br addr show dev lan-shim; ip -br addr show dev cloud-shim; nmcli connection show --active"
else
  echo "Check mode only — nothing was changed. Re-run with --apply (root, LAB_CONFIRM=YES) after review, or use root-bootstrap.sh."
fi
