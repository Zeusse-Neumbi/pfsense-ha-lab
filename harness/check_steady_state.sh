#!/usr/bin/env bash
# Steady-state gate: run BEFORE any fault injection or experiment run.
#
# Healthy (default STEADY_STATE_PFSYNC=on) = fw1/fw2 domains running,
# FW1 MASTER / FW2 BACKUP on both CARP VIPs (LAN vhid 1, WAN vhid 2), pfsync
# Creator/Host IDs 1+2 and syncok=1 on both nodes, Kea DHCPv4 HA active with
# its TCP 8765 listener/peer session on both nodes, and clean pings to the LAN
# CARP VIP (default 20 pings at 1 s). With STEADY_STATE_PFSYNC=off (E04
# ablation cell), pfsync config must be disabled and pfsync0 inactive instead
# of the pfsync syncdev checks; every other check still applies.
#
# Read-only: SSH runs with BatchMode=yes and only reads state; this script
# never changes a firewall, VM link, or container. Exit 0 = ready, 1 = not
# ready, 2 = usage/tooling error (fail closed).
set -u

VIRSH_URI="${VIRSH_URI:-qemu:///system}"
LAB_FW1="${LAB_FW1:-10.10.20.252}"
LAB_FW2="${LAB_FW2:-10.10.20.253}"
LAB_SSH_USER="${LAB_SSH_USER:-admin}"
PING_COUNT="${STEADY_STATE_PING_COUNT:-20}"
PING_INTERVAL="${STEADY_STATE_PING_INTERVAL:-1}"
PING_TIMEOUT="${STEADY_STATE_PING_TIMEOUT:-2}"
PFSYNC_MODE="${STEADY_STATE_PFSYNC:-on}"
LAN_VIP="10.10.20.254"

usage() {
  cat <<'EOF'
Usage: check_steady_state.sh [--help]

Read-only steady-state gate for M4 experiments. Checks fw1/fw2 running,
FW1 MASTER / FW2 BACKUP on both CARP VIPs, pfsync IDs 1+2 and syncok=1 on
both nodes, Kea DHCPv4 HA active with TCP 8765 listener/peer session, and
clean pings to the LAN CARP VIP. Exit 0 healthy, 1 not ready, 2 usage/tooling.

Environment overrides (tests/maintenance):
  VIRSH_URI                 libvirt URI (default qemu:///system)
  LAB_FW1 / LAB_FW2         firewall management addresses
  LAB_SSH_USER              SSH user (default admin)
  STEADY_STATE_PING_COUNT   ping count (default 20)
  STEADY_STATE_PING_INTERVAL ping interval seconds (default 1)
  STEADY_STATE_PING_TIMEOUT  per-reply timeout seconds (default 2)
  STEADY_STATE_PFSYNC        on (default) or off (E04 pfsync-ablation cell)
EOF
}

if (( $# > 1 )); then
  echo "steady-state: unexpected extra arguments" >&2
  usage >&2
  exit 2
fi
case "${1:-}" in
  --help|-h) usage; exit 0 ;;
  "") ;;
  *) echo "steady-state: unknown argument: $1" >&2; usage >&2; exit 2 ;;
esac

if ! [[ "$PING_COUNT" =~ ^[0-9]+$ ]] || (( PING_COUNT < 1 || PING_COUNT > 300 )); then
  echo "steady-state: STEADY_STATE_PING_COUNT must be 1..300 (got '$PING_COUNT')" >&2
  exit 2
fi
if ! [[ "$PING_INTERVAL" =~ ^[0-9]+([.][0-9]+)?$ ]]; then
  echo "steady-state: STEADY_STATE_PING_INTERVAL must be numeric (got '$PING_INTERVAL')" >&2
  exit 2
fi
if ! [[ "$PING_TIMEOUT" =~ ^[0-9]+$ ]] || (( PING_TIMEOUT < 1 )); then
  echo "steady-state: STEADY_STATE_PING_TIMEOUT must be a positive integer" >&2
  exit 2
fi
if [[ "$PFSYNC_MODE" != "on" && "$PFSYNC_MODE" != "off" ]]; then
  echo "steady-state: STEADY_STATE_PFSYNC must be 'on' or 'off' (got '$PFSYNC_MODE')" >&2
  exit 2
fi

FAILURES=0
pass() { printf 'PASS %s\n' "$*"; }
fail() { printf 'FAIL %s\n' "$*" >&2; FAILURES=$((FAILURES + 1)); }

for tool in virsh docker ssh ping; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "FAIL required tool missing: $tool" >&2
    FAILURES=$((FAILURES + 1))
  fi
done
if (( FAILURES > 0 )); then
  echo "steady-state: NOT READY (missing tooling)" >&2
  exit 2
fi

for domain in fw1 fw2; do
  state="$(virsh -c "$VIRSH_URI" domstate "$domain" 2>/dev/null || true)"
  if [[ "$state" == "running" ]]; then
    pass "domain $domain running"
  else
    fail "domain $domain is '${state:-unknown}' (expected running)"
  fi
done
if (( FAILURES > 0 )); then
  echo "steady-state: NOT READY ($FAILURES failed check(s))" >&2
  exit 1
fi

# One read-only remote snapshot per node, section-tagged for parsing.
remote_snapshot() {
  local host="$1"
  ssh -o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=yes \
    "$LAB_SSH_USER@$host" '
      echo "__CARP0__"; ifconfig vtnet0 2>/dev/null | grep "carp:" || true
      echo "__CARP1__"; ifconfig vtnet1 2>/dev/null | grep "carp:" || true
      echo "__PFSYNC_IDS__"; pfctl -sc 2>/dev/null || true
      echo "__PFSYNC_IF__"; ifconfig pfsync0 2>/dev/null | grep -E "syncdev:|syncpeer:|syncok:" || true
      echo "__KEA__"; /usr/local/sbin/keactrl status 2>&1 || true
      echo "__SOCK__"; sockstat -4 2>/dev/null | grep kea-dhcp4 || true
      echo "__HASYNC__"; if grep -q "<pfsyncenabled>on</pfsyncenabled>" /conf/config.xml 2>/dev/null; then echo on; else echo off; fi
      echo "__END__"
    ' 2>/dev/null
}

extract_section() {
  local text="$1" start="$2" end="$3"
  awk -v s="__${start}__" -v e="__${end}__" '
    $0 == s { in_section = 1; next }
    e != "" && $0 == e { in_section = 0 }
    in_section { print }
  ' <<<"$text"
}

check_host() {
  local label="$1" snap="$2" role="$3" local_ip="$4" peer_ip="$5"
  local state sec ids local_re peer_re

  # CARP: vtnet0 = WAN (vhid 2), vtnet1 = LAN (vhid 1).
  sec="$(extract_section "$snap" CARP0 CARP1)"
  state="$(awk '$1 == "carp:" && $3 == "vhid" && $4 == 2 { print $2; exit }' <<<"$sec")"
  if [[ "$state" == "$role" ]]; then
    pass "$label CARP WAN vhid2 $state"
  else
    fail "$label CARP WAN vhid2 is '${state:-missing}' (expected $role; INIT/backup or missing)"
  fi
  sec="$(extract_section "$snap" CARP1 PFSYNC_IDS)"
  state="$(awk '$1 == "carp:" && $3 == "vhid" && $4 == 1 { print $2; exit }' <<<"$sec")"
  if [[ "$state" == "$role" ]]; then
    pass "$label CARP LAN vhid1 $state"
  else
    fail "$label CARP LAN vhid1 is '${state:-missing}' (expected $role; INIT/backup or missing)"
  fi

  if [[ "$PFSYNC_MODE" == "off" ]]; then
    sec="$(extract_section "$snap" HASYNC END)"
    if [[ "$(tr -d '[:space:]' <<<"$sec")" == "off" ]]; then
      pass "$label pfsync disabled in config"
    else
      fail "$label pfsync config is not disabled (expected hasync/pfsyncenabled off; got '${sec:-missing}')"
    fi
    sec="$(extract_section "$snap" PFSYNC_IF HASYNC)"
    if grep -Eq 'syncdev:' <<<"$sec"; then
      fail "$label pfsync0 is still active (syncdev present; expected pfsync off): $(tr '\n' ' ' <<<"$sec")"
    else
      pass "$label pfsync0 inactive (no syncdev; pfsync off)"
    fi
  else
    # pfsync Creator/Host IDs must be exactly 1 and 2 on both nodes.
    ids="$(extract_section "$snap" PFSYNC_IDS PFSYNC_IF | tr 'A-F' 'a-f' |
      grep -E '^[0-9a-f]{8}$' | sort -u | tr '\n' ' ')"
    if [[ "$ids" == "00000001 00000002 " ]]; then
      pass "$label pfsync Creator IDs 1 and 2"
    else
      fail "$label pfsync Creator IDs are '${ids:-missing}' (expected 00000001 and 00000002)"
    fi

    sec="$(extract_section "$snap" PFSYNC_IF KEA)"
    if grep -Eq 'syncdev:[[:space:]]*vtnet2' <<<"$sec" &&
       grep -Eq "syncpeer:[[:space:]]*${peer_ip//./\\.}([[:space:]]|$)" <<<"$sec" &&
       grep -Eq 'syncok:[[:space:]]*1([[:space:]]|$)' <<<"$sec"; then
      pass "$label pfsync0 syncdev vtnet2 syncpeer $peer_ip syncok 1"
    else
      fail "$label pfsync0 not healthy (need syncdev vtnet2, syncpeer $peer_ip, syncok 1): $(tr '\n' ' ' <<<"$sec")"
    fi
  fi

  sec="$(extract_section "$snap" KEA SOCK)"
  if grep -Eq '^DHCPv4 server:[[:space:]]*active$' <<<"$sec"; then
    pass "$label Kea DHCPv4 server active"
  else
    fail "$label Kea DHCPv4 server is not active"
  fi

  sec="$(extract_section "$snap" SOCK END)"
  local_re="${local_ip//./\\.}"
  peer_re="${peer_ip//./\\.}"
  if grep -Eq "kea-dhcp4[[:space:]].*[[:space:]]tcp4[[:space:]]+${local_re}:8765[[:space:]]+\\*:\\*" <<<"$sec"; then
    pass "$label Kea TCP 8765 listener"
  else
    fail "$label Kea TCP 8765 listener missing"
  fi
  if grep -Eq "kea-dhcp4[[:space:]].*[[:space:]]tcp4[[:space:]]+${local_re}:[0-9]+[[:space:]]+${peer_re}:8765" <<<"$sec"; then
    pass "$label Kea HA peer session to $peer_ip:8765"
  else
    fail "$label Kea HA peer session to $peer_ip:8765 missing"
  fi
}

fw1_snap="$(remote_snapshot "$LAB_FW1")"
fw1_ssh_rc=$?
if (( fw1_ssh_rc != 0 )); then
  fail "SSH to fw1 ($LAB_FW1) failed (rc=$fw1_ssh_rc)"
fi
fw2_snap="$(remote_snapshot "$LAB_FW2")"
fw2_ssh_rc=$?
if (( fw2_ssh_rc != 0 )); then
  fail "SSH to fw2 ($LAB_FW2) failed (rc=$fw2_ssh_rc)"
fi
check_host FW1 "$fw1_snap" MASTER 172.16.20.1 172.16.20.2
check_host FW2 "$fw2_snap" BACKUP 172.16.20.2 172.16.20.1

if (( FAILURES == 0 )); then
  ping_out="$(ping -c "$PING_COUNT" -i "$PING_INTERVAL" -W "$PING_TIMEOUT" "$LAN_VIP" 2>&1)"
  ping_rc=$?
  if (( ping_rc == 0 )) && grep -Eq '0% packet loss' <<<"$ping_out"; then
    pass "LAN VIP $LAN_VIP ping $PING_COUNT/$PING_COUNT (0% loss, interval ${PING_INTERVAL}s)"
  else
    fail "LAN VIP $LAN_VIP ping failed (rc=$ping_rc): $(tr '\n' ' ' <<<"$ping_out")"
  fi
fi

if (( FAILURES == 0 )); then
  echo "steady-state: OK (all checks passed)"
  exit 0
fi
echo "steady-state: NOT READY ($FAILURES failed check(s))" >&2
exit 1
