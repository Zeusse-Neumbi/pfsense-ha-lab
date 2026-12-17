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
# It also persists net.ipv4.ip_forward=1 and disables the bridge-netfilter
# calls (net.bridge.bridge-nf-call-{iptables,ip6tables,arptables}=0) in
# /etc/sysctl.d/99-pfsense-ha-lab.conf, and writes br_netfilter to
# /etc/modules-load.d/pfsense-ha-lab.conf so those sysctls exist at boot
# (systemd-modules-load runs before systemd-sysctl). With br_netfilter
# loaded, a VM WAN frame from a vnet is traversed twice: a bridged pass
# (iif br-cloud oif br-cloud) and the real routed pass (iif cloud-shim
# oif <uplink>). Conntrack/NAT binds during the bridged pass, so the
# routed packet leaves the uplink un-SNATed (#108).
#
# No firewall/NAT rules are configured here; that is M2 (#13).
set -euo pipefail

SYSCTL_FILE="/etc/sysctl.d/99-pfsense-ha-lab.conf"
MODULES_LOAD_FILE="/etc/modules-load.d/pfsense-ha-lab.conf"
BRIDGE_NF_SYSCTLS=(
  net.bridge.bridge-nf-call-iptables
  net.bridge.bridge-nf-call-ip6tables
  net.bridge.bridge-nf-call-arptables
)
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
  Also persists net.ipv4.ip_forward=1 and
  net.bridge.bridge-nf-call-{iptables,ip6tables,arptables}=0 in
  /etc/sysctl.d/99-pfsense-ha-lab.conf, and br_netfilter in
  /etc/modules-load.d/pfsense-ha-lab.conf so the bridge-netfilter sysctls
  exist at boot (systemd-modules-load runs before systemd-sysctl).
  Bridge-netfilter calls are disabled because br_netfilter traverses a
  bridge->macvlan cloud-shim frame twice, binding conntrack/NAT to the
  bridged pass so VM egress leaves un-SNATed (#108).
  Verifies afterwards, polling up to ~15s for NetworkManager to settle
  and asserting persistent profile properties (bridge.stp/multicast-snooping
  no, macvlan parent/mode/tap, ipv4 addresses/methods, autoconnect yes)
  as well as live state (non-zero exit on mismatch).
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

# Read-only probe: is the NetworkManager profile currently active?
# Returns 0 = active, 1 = a successful query confirmed it is inactive,
# 2 = the state could not be determined (nmcli missing, query failed,
# or an unrecognised state string). LC_ALL=C keeps nmcli's state word
# untranslated ("activated"); the prefix match also accepts a decorated
# active state such as "activated (externally)". Callers must fail
# closed on 2 and never modify/activate a profile whose state is unknown.
connection_is_active() {
  command -v nmcli >/dev/null 2>&1 || return 2
  local state rc=0
  state="$(LC_ALL=C nmcli -g GENERAL.STATE connection show "$1" 2>/dev/null)" || rc=$?
  if [[ "$rc" -ne 0 ]]; then
    return 2
  fi
  case "$state" in
    activated*)
      return 0
      ;;
    "" | disconnected | unavailable | unknown | dormant | asleep)
      return 1
      ;;
    *)
      # "activating"/"deactivating"/garbage: do not touch it.
      return 2
      ;;
  esac
}

# skip_if_active NAME: decide whether the caller must leave the profile
# alone. Returns 0 when it is active (message printed, caller skips),
# 1 when it is confirmed inactive (caller may modify/activate), and 2
# when the state query failed (caller must abort without touching it).
skip_if_active() {
  local name="$1" status=0
  connection_is_active "$name" || status=$?
  case "$status" in
    0)
      printf '[skip] %s is already active; leaving it untouched\n' "$name"
      return 0
      ;;
    1)
      return 1
      ;;
    *)
      printf 'error: cannot determine active state of %s; refusing to modify or activate it\n' "$name" >&2
      return 2
      ;;
  esac
}

ensure_bridge() {
  local name="$1"
  local ifname="$2"
  if connection_exists "$name"; then
    # Never reapply an active profile: `nmcli connection modify` + `up`
    # reactivates the bridge, detaches libvirt vnet taps and can leave the
    # macvlan shims unavailable while fw1/fw2 run (#93). Leave active
    # profiles untouched; verify_all still asserts their persistent and
    # live properties, so a wrong setting fails loudly for the operator
    # instead of being silently "fixed" under running VMs. Fail closed if
    # the active state cannot be read (#94 review).
    local active_status=0
    skip_if_active "$name" || active_status=$?
    case "$active_status" in
      0) return 0 ;;
      1) ;;
      *) return 1 ;;
    esac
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
    # Same rule as ensure_bridge: modifying + upping an active macvlan
    # profile reattaches the shim and breaks connectivity for running VMs
    # (#93). Skip it; verification catches any persistent-state mismatch.
    # Fail closed if the active state cannot be read (#94 review).
    local active_status=0
    skip_if_active "$name" || active_status=$?
    case "$active_status" in
      0) return 0 ;;
      1) ;;
      *) return 1 ;;
    esac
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
  local key
  local -a sysctl_args=(net.ipv4.ip_forward=1)
  for key in "${BRIDGE_NF_SYSCTLS[@]}"; do
    sysctl_args+=("$key=0")
  done
  if [[ "$APPLY" == "1" ]]; then
    {
      printf 'net.ipv4.ip_forward=1\n'
      for key in "${BRIDGE_NF_SYSCTLS[@]}"; do
        printf '%s=0\n' "$key"
      done
    } > "$SYSCTL_FILE"
    chmod 0644 "$SYSCTL_FILE"
    printf 'br_netfilter\n' > "$MODULES_LOAD_FILE"
    chmod 0644 "$MODULES_LOAD_FILE"
    printf 'Persisted forwarding and bridge-netfilter disable in %s (+ %s)\n' \
      "$SYSCTL_FILE" "$MODULES_LOAD_FILE"
  else
    printf '[check] write to %s (chmod 0644):\n' "$SYSCTL_FILE"
    printf '  net.ipv4.ip_forward=1\n'
    for key in "${BRIDGE_NF_SYSCTLS[@]}"; do
      printf '  %s=0\n' "$key"
    done
    printf '[check] write "br_netfilter" to %s (chmod 0644)\n' "$MODULES_LOAD_FILE"
  fi
  run modprobe br_netfilter
  run sysctl -w "${sysctl_args[@]}"
}

VERIFY_MESSAGES=()

fail_verify() {
  VERIFY_MESSAGES+=("$1")
  VERIFY_FAILURES=$((VERIFY_FAILURES + 1))
}

# Persistent-profile assertion helpers (not only live device state).
profile_value() {
  nmcli -g "$1" connection show "$2" 2>/dev/null || true
}

check_profile_value() {
  local profile="$1" field="$2" expected="$3" value
  value="$(profile_value "$field" "$profile")"
  if [[ "$value" != "$expected" ]]; then
    fail_verify "profile $profile $field is not '$expected' (got: ${value:-missing})"
  fi
}

# Like check_profile_value, but accept any of the remaining arguments.
# Needed for macvlan.mode: `nmcli -g` prints the parsable enum (2 for
# bridge on NetworkManager 1.46), while other spellings of the same
# mode print the word "bridge". Both spellings mean bridge mode; any
# other value is still rejected.
check_profile_value_any() {
  local profile="$1" field="$2" expected value
  shift 2
  value="$(profile_value "$field" "$profile")"
  for expected in "$@"; do
    if [[ "$value" == "$expected" ]]; then
      return 0
    fi
  done
  fail_verify "profile $profile $field is not '$*' (got: ${value:-missing})"
}

check_profile_contains() {
  local profile="$1" field="$2" needle="$3" value
  value="$(profile_value "$field" "$profile")"
  if ! printf '%s\n' "$value" | grep -Fq -- "$needle"; then
    fail_verify "profile $profile $field does not contain '$needle' (got: ${value:-missing})"
  fi
}

verify_once() {
  VERIFY_FAILURES=0
  VERIFY_MESSAGES=()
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
    check_profile_value "$name" connection.autoconnect yes
    check_profile_value "$name" connection.interface-name "$dev"
    if ! nmcli -t -f NAME,DEVICE connection show --active 2>/dev/null | grep -Fxq "${name}:${dev}"; then
      fail_verify "profile $name is not active on device $dev"
    fi
  done

  # Persistent profile properties (survive reboot even when a live
  # device is briefly down / has no carrier while the VMs are off).
  for name in lab-br-lan lab-br-sync lab-br-cloud; do
    check_profile_value "$name" bridge.stp no
    check_profile_value "$name" bridge.multicast-snooping no
    check_profile_value "$name" ipv4.method disabled
    check_profile_value "$name" ipv6.method disabled
  done
  check_profile_value lab-lan-shim macvlan.parent br-lan
  check_profile_value_any lab-lan-shim macvlan.mode 2 bridge
  check_profile_value lab-lan-shim macvlan.tap no
  check_profile_value lab-lan-shim ipv4.method manual
  check_profile_contains lab-lan-shim ipv4.addresses 10.10.20.2/24
  check_profile_value lab-lan-shim ipv6.method disabled
  check_profile_value lab-cloud-shim macvlan.parent br-cloud
  check_profile_value_any lab-cloud-shim macvlan.mode 2 bridge
  check_profile_value lab-cloud-shim macvlan.tap no
  check_profile_value lab-cloud-shim ipv4.method manual
  check_profile_contains lab-cloud-shim ipv4.addresses 10.10.10.1/24
  check_profile_value lab-cloud-shim ipv6.method disabled

  value="$(sysctl -n net.ipv4.ip_forward 2>/dev/null || true)"
  value="${value//[[:space:]]/}"
  if [[ "$value" != "1" ]]; then
    fail_verify "sysctl net.ipv4.ip_forward is not 1 (got: ${value:-missing})"
  fi
  if ! grep -Fxq 'net.ipv4.ip_forward=1' "$SYSCTL_FILE" 2>/dev/null; then
    fail_verify "persisted forwarding line missing in $SYSCTL_FILE"
  fi
  for name in "${BRIDGE_NF_SYSCTLS[@]}"; do
    value="$(sysctl -n "$name" 2>/dev/null || true)"
    value="${value//[[:space:]]/}"
    if [[ "$value" != "0" ]]; then
      fail_verify "sysctl $name is not 0 (got: ${value:-missing})"
    fi
    if ! grep -Fxq "$name=0" "$SYSCTL_FILE" 2>/dev/null; then
      fail_verify "persisted '$name=0' line missing in $SYSCTL_FILE"
    fi
  done
  if ! grep -Fxq 'br_netfilter' "$MODULES_LOAD_FILE" 2>/dev/null; then
    fail_verify "'br_netfilter' line missing in $MODULES_LOAD_FILE"
  fi

  if [[ "$VERIFY_FAILURES" -eq 0 ]]; then
    return 0
  fi
  return 1
}

# Poll up to ~15 s for NetworkManager to settle (devices/addresses may
# lag `nmcli connection up` by a few seconds) instead of failing on an
# immediate check. Only the final attempt's failures are reported.
verify_all() {
  local deadline=$((SECONDS + 15)) attempt=0 msg
  while :; do
    attempt=$((attempt + 1))
    if verify_once; then
      echo "Verification OK: bridges, shims, NM profiles, forwarding and bridge-netfilter disable are as expected. (settled after ${attempt} attempt(s))"
      return 0
    fi
    if [[ "$SECONDS" -ge "$deadline" ]]; then
      for msg in "${VERIFY_MESSAGES[@]}"; do
        printf 'FAIL: %s\n' "$msg" >&2
      done
      printf 'Verification FAILED (%s check(s))\n' "$VERIFY_FAILURES" >&2
      return 1
    fi
    sleep 1
  done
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
  for cmd in nmcli ip sysctl flock sleep modprobe; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
      echo "Refusing to apply: required command not found: $cmd" >&2
      exit 1
    fi
  done
  # Serialize against root-bootstrap.sh / a concurrent --apply (apt/NM
  # race). Re-entry safe: root-bootstrap.sh exports
  # PFSENSE_HA_LAB_LOCK_HELD=1 after acquiring the lock itself, so the
  # nested call from it does not try to flock again.
  if [[ "${PFSENSE_HA_LAB_LOCK_HELD:-}" != "1" ]]; then
    exec 9>"/run/lock/pfsense-ha-lab.lock"
    if ! flock -n 9; then
      echo "Refusing to apply: another run holds /run/lock/pfsense-ha-lab.lock" >&2
      exit 1
    fi
    export PFSENSE_HA_LAB_LOCK_HELD=1
  fi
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
