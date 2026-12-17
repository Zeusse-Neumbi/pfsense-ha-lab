#!/usr/bin/env bash
# Read-only connectivity matrix checker for the pfSense HA lab containers.
#
# Only local reads run here: docker inspect/exec, ping, curl, nc, wget and
# timeout. No sudo, no container restart, no configuration change. Every
# check prints PASS or FAIL; the exit status is non-zero if any check fails.
#
# Usage: ./check-connectivity.sh [--help]
set -uo pipefail

WEB_IP=10.10.20.10
DNS_IP=10.10.20.11
SYSLOG_IP=10.10.20.12
CLIENT_IP=10.10.20.100
KALI_IP=10.10.20.101
CLOUD_TESTER_IP=10.10.10.100
LAN_SHIM_IP=10.10.20.2
CLOUD_SHIM_IP=10.10.10.1
LAN_VIP=10.10.20.254
WAN_VIP=10.10.10.254

PASSED=0
FAILED=0

usage() {
  cat <<'EOF'
Usage: ./check-connectivity.sh [--help]

Check-only connectivity matrix for the pfSense HA lab (no sudo, no restarts):
core containers at their planned IPs, host<->LAN, containers<->web,
containers<->services, cloud-tester<->WAN VIP and client<->Internet.

Exit status is non-zero if any check fails. End-to-end DNS resolution and
DHCP leases through the CARP VIP are verified separately by M3 #16
(playbooks/verify-services.yml and snapshot services-ready).
EOF
}

if (( $# > 1 )); then
  echo "No arguments accepted besides --help." >&2
  exit 2
fi
case "${1:-}" in
  "") ;;
  -h|--help) usage; exit 0 ;;
  *) echo "Unknown argument: $1" >&2; usage >&2; exit 2 ;;
esac

for tool in docker ping curl timeout; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "Missing required host tool: $tool" >&2
    exit 1
  fi
done

pass() { PASSED=$((PASSED + 1)); printf 'PASS %s\n' "$1"; }
fail() { FAILED=$((FAILED + 1)); printf 'FAIL %s\n' "$1"; }

# run_check <description> <command...>
run_check() {
  local description=$1
  shift
  if "$@" >/dev/null 2>&1; then
    pass "$description"
  else
    fail "$description"
  fi
}

check_container() {
  local name=$1 expected_ip=$2 running ips
  running=$(docker inspect -f '{{.State.Running}}' "$name" 2>/dev/null) || running=false
  ips=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' "$name" 2>/dev/null) || ips=
  if [[ $running == true && " $ips " == *" $expected_ip "* ]]; then
    pass "container $name running at $expected_ip"
  else
    fail "container $name expected running at $expected_ip (running=${running:-unknown}, ips=${ips:-none})"
  fi
}

check_ping() {
  local from=$1 target=$2
  if [[ $from == host ]]; then
    run_check "host -> $target ping" ping -c 1 -W 2 "$target"
  else
    run_check "$from -> $target ping" docker exec "$from" ping -c 1 -W 2 "$target"
  fi
}

check_tcp() {
  local from=$1 target=$2 port=$3
  run_check "$from -> $target:$port TCP" docker exec "$from" nc -z -w 3 "$target" "$port"
}

check_wget() {
  local from=$1 url=$2
  run_check "$from -> $url" docker exec "$from" wget -q -O /dev/null -T 5 "$url"
}

# bash /dev/tcp HTTP check for images that only ship bash (kali, syslog).
check_bash_http() {
  local container=$1 response
  response=$(timeout 8 docker exec "$container" bash -c \
    "exec 3<>/dev/tcp/$WEB_IP/80; printf 'GET / HTTP/1.0\r\nHost: $WEB_IP\r\n\r\n' >&3; head -n 1 <&3" 2>/dev/null) || response=
  if [[ $response == *"200 OK"* ]]; then
    pass "$container -> web HTTP 200 (bash /dev/tcp)"
  else
    fail "$container -> web HTTP 200 (bash /dev/tcp), got: ${response:-no response}"
  fi
}

echo "== Containers =="
check_container lab-web "$WEB_IP"
check_container lab-dns "$DNS_IP"
check_container lab-syslog "$SYSLOG_IP"
check_container lab-client "$CLIENT_IP"
check_container lab-kali "$KALI_IP"
check_container lab-cloud-tester "$CLOUD_TESTER_IP"

echo
echo "== Host <-> LAN =="
for ip in "$WEB_IP" "$DNS_IP" "$SYSLOG_IP" "$CLIENT_IP" "$KALI_IP" "$LAN_VIP"; do
  check_ping host "$ip"
done
code=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 "http://$WEB_IP/") || code=000
if [[ $code == 200 ]]; then
  pass "host -> web http://$WEB_IP/ returns 200"
else
  fail "host -> web http://$WEB_IP/ expected 200, got $code"
fi
check_ping lab-client "$LAN_SHIM_IP"

echo
echo "== Containers <-> web =="
run_check "lab-client -> web HTTP 200" docker exec lab-client curl -fsS -o /dev/null --max-time 5 "http://$WEB_IP/"
check_wget lab-dns "http://$WEB_IP/"
check_bash_http lab-kali
check_bash_http lab-syslog

echo
echo "== Containers <-> services =="
check_tcp lab-client "$DNS_IP" 53
check_tcp lab-client "$SYSLOG_IP" 514
check_ping lab-client "$LAN_VIP"

echo
echo "== Cloud tester <-> VIP =="
check_ping lab-cloud-tester "$WAN_VIP"
check_ping lab-cloud-tester "$CLOUD_SHIM_IP"

echo
echo "== Client <-> Internet =="
check_ping lab-client 8.8.8.8
check_tcp lab-client 1.1.1.1 443
check_wget lab-client https://example.com/

echo
printf 'Summary: %d passed, %d failed\n' "$PASSED" "$FAILED"
echo "Note: DNS resolution and DHCP leases through the CARP VIP are covered by M3 #16 (verify-services.yml; snapshot services-ready)."
if (( FAILED > 0 )); then
  echo "Connectivity matrix: FAIL"
  exit 1
fi
echo "Connectivity matrix: PASS"
