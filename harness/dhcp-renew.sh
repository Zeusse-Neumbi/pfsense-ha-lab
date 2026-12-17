#!/usr/bin/env bash
# DHCP lease probe (E06) and read-only Kea HA status for the pfSense HA lab.
#
# probe (default): acquire a DHCP lease from the lab LAN WITHOUT touching
#   lab-client's static eth0 address, route or DNS. A temporary macvlan
#   interface is created inside lab-client (default dhcp0, MAC
#   02:00:00:00:06:06), busybox udhcpc runs with a logging-only -s script that
#   never configures the interface, and the interface is deleted afterwards.
#   No DHCPRELEASE is sent: every run is a fresh DISCOVER/REQUEST/OFFER/ACK
#   and the fixed probe MAC reuses one pool lease instead of burning a new
#   address per run. The lease expires server-side after its lease time.
#
# kea-status: read-only SSH snapshot of Kea DHCPv4 HA on both firewalls
#   (keactrl status, HA config roles/URLs, TCP 8765 listener/peer session and
#   a lease CSV summary). It never writes to a firewall.
#
# Usage:
#   harness/dhcp-renew.sh [probe] [--log FILE] [--iface IFACE] [--mac MAC]
#                         [--tries N] [--interval SEC]
#   harness/dhcp-renew.sh kea-status [--log FILE]
#
# Output is machine-readable key=value lines on stdout (UTC timestamps).
# Exit codes: 0 lease obtained / status printed, 1 no lease or node
# unreachable, 2 usage or tooling error.
#
# Environment overrides:
#   LAB_CLIENT        client container name        (default lab-client)
#   DHCP_PROBE_LINK   container interface to macvlan from (default eth0)
#   DHCP_PROBE_IFNAME temporary interface name     (default dhcp0)
#   LAB_FW1/LAB_FW2   firewall management addresses (10.10.20.252/.253)
#   LAB_SSH_USER      SSH user for kea-status      (default admin)
set -euo pipefail

LAB_CLIENT="${LAB_CLIENT:-lab-client}"
LAB_FW1="${LAB_FW1:-10.10.20.252}"
LAB_FW2="${LAB_FW2:-10.10.20.253}"
LAB_SSH_USER="${LAB_SSH_USER:-admin}"

MODE="probe"
MODE_SET=0
LOG=""
IFACE_OVERRIDE=""
MAC="02:00:00:00:06:06"
TRIES=3
INTERVAL=3
PROBE_OPTS_USED=0

OUT=()

err() { printf 'dhcp-renew: %s\n' "$*" >&2; }

usage() {
  cat <<'EOF'
Usage: dhcp-renew.sh [probe] [options]
       dhcp-renew.sh kea-status [--log FILE]

Modes:
  probe        acquire a DHCP lease from the lab LAN via a temporary macvlan in
               lab-client and log it; the static eth0 address is left untouched
               (default mode)
  kea-status   read-only Kea DHCPv4 HA snapshot from both firewalls

Probe options:
  --iface IFACE   use an existing container interface instead of creating the
                  temporary macvlan (the lease is still never applied)
  --mac MAC       MAC for the temporary macvlan (default 02:00:00:00:06:06;
                  ignored with --iface)
  --tries N       DHCP discover attempts (default 3)
  --interval SEC  seconds between attempts (default 3)

Common options:
  --log FILE      append the key=value output to FILE as well
  -h, --help      show this help

Environment overrides: LAB_CLIENT, DHCP_PROBE_LINK, DHCP_PROBE_IFNAME,
LAB_FW1, LAB_FW2, LAB_SSH_USER.
Exit codes: 0 lease obtained / status printed, 1 no lease or node
unreachable, 2 usage or tooling error.
EOF
}

need_tool() {
  if ! command -v "$1" >/dev/null 2>&1; then
    err "required tool missing: $1"
    exit 2
  fi
}

emit() { OUT+=("$*"); }

flush() {
  ((${#OUT[@]})) || return 0
  if [[ -n "$LOG" ]]; then
    printf '%s\n' "${OUT[@]}" | tee -a "$LOG"
  else
    printf '%s\n' "${OUT[@]}"
  fi
}

option_value() {
  if (($# < 2)) || [[ -z "$2" ]]; then
    err "option $1 needs a value"
    usage >&2
    exit 2
  fi
}

while (($#)); do
  case "$1" in
    probe|kea-status|kea_status)
      if ((MODE_SET)); then
        err "only one mode may be given"
        exit 2
      fi
      MODE="$1"
      if [[ "$MODE" == "kea_status" ]]; then
        MODE="kea-status"
      fi
      MODE_SET=1
      shift
      ;;
    --log)
      option_value "$@"
      LOG="$2"
      shift 2
      ;;
    --iface)
      option_value "$@"
      IFACE_OVERRIDE="$2"
      PROBE_OPTS_USED=1
      shift 2
      ;;
    --mac)
      option_value "$@"
      MAC="$2"
      PROBE_OPTS_USED=1
      shift 2
      ;;
    --tries)
      option_value "$@"
      TRIES="$2"
      PROBE_OPTS_USED=1
      shift 2
      ;;
    --interval)
      option_value "$@"
      INTERVAL="$2"
      PROBE_OPTS_USED=1
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      err "unknown argument: $1"
      usage >&2
      exit 2
      ;;
  esac
done

if [[ "$MODE" != "probe" ]] && ((PROBE_OPTS_USED)); then
  err "--iface/--mac/--tries/--interval only apply to probe mode"
  exit 2
fi

if [[ ! "$MAC" =~ ^([[:xdigit:]]{2}:){5}[[:xdigit:]]{2}$ ]]; then
  err "invalid MAC address: $MAC"
  exit 2
fi
if [[ ! "$TRIES" =~ ^[0-9]+$ ]] || ((TRIES < 1 || TRIES > 10)); then
  err "--tries must be 1..10 (got '$TRIES')"
  exit 2
fi
if [[ ! "$INTERVAL" =~ ^[0-9]+$ ]] || ((INTERVAL < 1 || INTERVAL > 30)); then
  err "--interval must be 1..30 seconds (got '$INTERVAL')"
  exit 2
fi
if [[ -n "$IFACE_OVERRIDE" && ! "$IFACE_OVERRIDE" =~ ^[[:alnum:]_.-]{1,15}$ ]]; then
  err "invalid interface name: $IFACE_OVERRIDE"
  exit 2
fi

probe() {
  need_tool docker

  if ! docker inspect "$LAB_CLIENT" >/dev/null 2>&1; then
    err "container not found: $LAB_CLIENT"
    exit 2
  fi
  local running
  running="$(docker inspect -f '{{.State.Running}}' "$LAB_CLIENT" 2>/dev/null || true)"
  if [[ "$running" != "true" ]]; then
    err "container is not running: $LAB_CLIENT"
    exit 2
  fi

  local iface link remote_script remote_log created started_utc start_epoch
  local rc elapsed udhcpc_out remote_dump key value event ip subnet mask
  local router dns serverid lease status iface_mac
  iface="${DHCP_PROBE_IFNAME:-dhcp0}"
  link="${DHCP_PROBE_LINK:-eth0}"
  if [[ ! "$iface" =~ ^[[:alnum:]_.-]{1,15}$ ]]; then
    err "invalid probe interface name: $iface"
    exit 2
  fi
  remote_script="/tmp/e06-dhcp-probe.sh"
  remote_log="/tmp/e06-dhcp-probe.env"
  created=0

  # Invoked indirectly by the EXIT trap below.
  # shellcheck disable=SC2317,SC2329
  cleanup() {
    local saved=$?
    if ((created)); then
      docker exec "$LAB_CLIENT" ip link del "$iface" >/dev/null 2>&1 || true
    fi
    docker exec "$LAB_CLIENT" rm -f "$remote_script" "$remote_log" >/dev/null 2>&1 || true
    return "$saved"
  }
  trap cleanup EXIT

  # Logging-only udhcpc hook: record the event environment and never touch the
  # interface (no ip address, route or resolv.conf changes).
  if ! docker exec -i "$LAB_CLIENT" sh -c 'cat > "$1"' sh "$remote_script" <<'REMOTE'
#!/bin/sh
event="${1:-unknown}"
out="${DHCP_PROBE_OUT:-/tmp/e06-dhcp-probe.env}"
{
  printf 'event=%s\n' "$event"
  printf 'ts_utc=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  for key in interface ip subnet mask router dns serverid lease broadcast domain; do
    eval "value=\${$key-}"
    [ -n "$value" ] && printf '%s=%s\n' "$key" "$value"
  done
} >>"$out"
exit 0
REMOTE
  then
    err "cannot install the udhcpc hook in $LAB_CLIENT"
    exit 2
  fi
  if ! docker exec "$LAB_CLIENT" chmod 755 "$remote_script"; then
    err "cannot make the udhcpc hook executable in $LAB_CLIENT"
    exit 2
  fi

  if [[ -n "$IFACE_OVERRIDE" ]]; then
    iface="$IFACE_OVERRIDE"
    if ! docker exec "$LAB_CLIENT" ip link show "$iface" >/dev/null 2>&1; then
      err "interface does not exist in $LAB_CLIENT: $iface"
      exit 2
    fi
  else
    created=1
    if ! docker exec "$LAB_CLIENT" sh -c '
        ip link del "$1" 2>/dev/null || true
        ip link add "$1" link "$2" type macvlan mode bridge
        ip link set dev "$1" address "$3"
        ip link set dev "$1" up
      ' sh "$iface" "$link" "$MAC"; then
      err "cannot create macvlan probe interface $iface on $link in $LAB_CLIENT"
      exit 2
    fi
  fi

  iface_mac="$(docker exec "$LAB_CLIENT" cat "/sys/class/net/$iface/address" 2>/dev/null || true)"
  started_utc="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  start_epoch="$(date +%s)"
  rc=0
  udhcpc_out="$(docker exec "$LAB_CLIENT" udhcpc -i "$iface" -n -q -f \
    -t "$TRIES" -T "$INTERVAL" -s "$remote_script" 2>&1)" || rc=$?
  elapsed=$(( $(date +%s) - start_epoch ))

  remote_dump=""
  if docker exec "$LAB_CLIENT" test -f "$remote_log" >/dev/null 2>&1; then
    remote_dump="$(docker exec "$LAB_CLIENT" cat "$remote_log")"
  fi

  event=""
  ip=""
  subnet=""
  mask=""
  router=""
  dns=""
  serverid=""
  lease=""
  while IFS='=' read -r key value; do
    case "$key" in
      event) event="$value" ;;
      ip) ip="$value" ;;
      subnet) subnet="$value" ;;
      mask) mask="$value" ;;
      router) router="$value" ;;
      dns) dns="$value" ;;
      serverid) serverid="$value" ;;
      lease) lease="$value" ;;
    esac
  done <<<"$remote_dump"

  status=1
  if ((rc == 0)) && [[ "$event" == "bound" || "$event" == "renew" ]]; then
    status=0
  fi

  emit "timestamp_utc=$started_utc"
  emit "mode=probe"
  emit "container=$LAB_CLIENT"
  emit "interface=$iface"
  emit "mac=${iface_mac:-unknown}"
  emit "event=${event:-none}"
  emit "offered_ip=${ip:-none}"
  emit "subnet=${subnet:-${mask:-none}}"
  emit "router=$(tr ' ' ',' <<<"${router:-none}")"
  emit "dns=$(tr ' ' ',' <<<"${dns:-none}")"
  emit "serverid=${serverid:-none}"
  emit "lease_seconds=${lease:-none}"
  emit "elapsed_seconds=$elapsed"
  emit "udhcpc_exit=$rc"
  emit "exit_status=$status"
  flush

  if ((status != 0)); then
    err "no DHCP lease obtained (udhcpc exit $rc)"
    if [[ -n "$udhcpc_out" ]]; then
      tail -n 3 <<<"$udhcpc_out" >&2
    fi
  fi
  exit "$status"
}

# Quoted value after the colon on a Kea config line (e.g. "role": "primary").
ha_string() {
  local value="${1#*:}"
  value="${value#"${value%%[![:space:]]*}"}"
  value="${value#\"}"
  printf '%s' "${value%%\"*}"
}

# Trailing numeric value on a Kea config line (e.g. "heartbeat-delay": 10000).
ha_number() {
  local value="${1#*:}"
  value="${value%%,*}"
  value="${value//[[:space:]]/}"
  printf '%s' "$value"
}

section() {
  local text="$1" start="$2" end="$3"
  awk -v s="__${start}__" -v e="__${end}__" '
    $0 == s { in_section = 1; next }
    e != "" && $0 == e { in_section = 0 }
    in_section { print }
  ' <<<"$text"
}

kea_status() {
  need_tool ssh

  local nodes=(fw1 "$LAB_FW1" fw2 "$LAB_FW2")
  local i node host rc snap kea this_server hb max_resp max_unacked
  local listener session ha_line role url hostname_line
  local -A peers=()
  local failures=0

  for ((i = 0; i < ${#nodes[@]}; i += 2)); do
    node="${nodes[i]}"
    host="${nodes[i + 1]}"
    rc=0
    snap="$(ssh -o BatchMode=yes -o ConnectTimeout=10 \
      -o StrictHostKeyChecking=yes "$LAB_SSH_USER@$host" sh -s <<'REMOTE'
echo __HOST__
hostname
echo __KEACTRL__
/usr/local/sbin/keactrl status 2>&1 | sed -n 's/^DHCPv4 server:[[:space:]]*//p'
echo __HA__
grep -E '"this-server-name"|"role"|"url"|"heartbeat-delay"|"max-response-delay"|"max-unacked-clients"' /usr/local/etc/kea/kea-dhcp4.conf 2>/dev/null || true
echo __SOCK__
sockstat -4 2>/dev/null | grep kea-dhcp4 || true
echo __LEASES__
f=/var/db/kea/dhcp4.leases
if [ -r "$f" ]; then
  echo "lease_file=$f"
  awk -F, -v now="$(date +%s)" 'NR==1{next} {rows++; seen[$1]=1; if ($5+0 > now) active++} END {printf "lease_rows=%d\nlease_addresses=%d\nlease_active=%d\n", rows, length(seen), active+0}' "$f"
else
  echo "lease_file=missing"
fi
echo __END__
REMOTE
)" || rc=$?

    if ((rc != 0)); then
      emit "${node}_host=$host"
      emit "${node}_ssh_exit=$rc"
      failures=$((failures + 1))
      continue
    fi

    kea="$(section "$snap" KEACTRL HA)"
    kea="${kea%%$'\n'*}"
    hostname_line="$(section "$snap" HOST KEACTRL)"
    emit "${node}_host=$host"
    emit "${node}_hostname=${hostname_line%%$'\n'*}"
    emit "${node}_kea_dhcp4=${kea:-unknown}"

    peers=()
    this_server=""
    hb=""
    max_resp=""
    max_unacked=""
    while IFS= read -r ha_line; do
      case "$ha_line" in
        *'"this-server-name"'*) this_server="$(ha_string "$ha_line")" ;;
        *'"role"'*) role="$(ha_string "$ha_line")" ;;
        *'"url"'*)
          url="$(ha_string "$ha_line")"
          if [[ -n "${role:-}" ]]; then
            peers["$role"]="$url"
          fi
          ;;
        *'"heartbeat-delay"'*) hb="$(ha_number "$ha_line")" ;;
        *'"max-response-delay"'*) max_resp="$(ha_number "$ha_line")" ;;
        *'"max-unacked-clients"'*) max_unacked="$(ha_number "$ha_line")" ;;
      esac
    done <<<"$(section "$snap" HA SOCK)"

    emit "${node}_ha_this_server=${this_server:-unknown}"
    while IFS= read -r role; do
      [[ -n "$role" ]] || continue
      emit "${node}_ha_peer_${role}=${peers[$role]}"
    done < <(printf '%s\n' "${!peers[@]}" | sort)
    emit "${node}_ha_heartbeat_delay=${hb:-unknown}"
    emit "${node}_ha_max_response_delay=${max_resp:-unknown}"
    emit "${node}_ha_max_unacked_clients=${max_unacked:-unknown}"

    listener=""
    session=""
    while read -r _ _ _ _ proto laddr faddr; do
      [[ "$proto" == "tcp4" ]] || continue
      if [[ "$faddr" == "*:*" && "$laddr" == *:8765 ]]; then
        listener="$laddr"
      elif [[ "$faddr" == *:8765 ]]; then
        session="${laddr}->${faddr}"
      fi
    done <<<"$(section "$snap" SOCK LEASES)"
    emit "${node}_ha_listener=${listener:-none}"
    emit "${node}_ha_peer_session=${session:-none}"

    while IFS='=' read -r key value; do
      [[ -n "$key" ]] || continue
      emit "${node}_${key}=${value}"
    done <<<"$(section "$snap" LEASES END)"
  done

  flush
  if ((failures > 0)); then
    err "kea-status: $failures node(s) unreachable"
    exit 1
  fi
}

case "$MODE" in
  probe) probe ;;
  kea-status) kea_status ;;
  *) err "unknown mode: $MODE"; exit 2 ;;
esac
