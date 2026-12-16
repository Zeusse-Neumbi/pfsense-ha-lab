#!/usr/bin/env bash
# External macvlan networks for the lab containers.
#
# SAFE BY DEFAULT: prints the commands only. Apply once the host bridges exist:
#   LAB_CONFIRM=YES ./create-networks.sh --apply
#
# Idempotent: an already-existing network is skipped, never re-created.
#
# lab-lan   parent=br-lan    gw=10.10.20.254 (CARP VIP)  reserved: shim/linuxsrv/fw
# lab-cloud parent=br-cloud  gw=10.10.10.1   (cloud-shim) reserved: fw/WAN VIP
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

# create_network <name> <docker network create args...>
create_network() {
  local name=$1
  shift
  if [[ "$APPLY" == "1" ]] && docker network inspect "$name" >/dev/null 2>&1; then
    echo "[skip] network $name already exists"
    return 0
  fi
  run docker network create "$@" "$name"
}

if [[ "$APPLY" == "1" && "${LAB_CONFIRM:-}" != "YES" ]]; then
  echo "Refusing to apply without LAB_CONFIRM=YES" >&2
  exit 1
fi

# docker's --aux-address is a map flag: it takes exactly one key=value per
# occurrence, so the flag is repeated for every reserved address. It reserves
# addresses Docker must never auto-assign to a container: non-container hosts
# (shims, pfSense interfaces, CARP VIPs). Container IPs are assigned explicitly
# by compose and MUST NOT be listed here (Docker would refuse the assignment).
# The gateway (lan-vip / cloud-gw) is reserved by Docker itself.
create_network lab-lan -d macvlan \
  --subnet=10.10.20.0/24 --gateway=10.10.20.254 \
  --aux-address "lan-shim=10.10.20.2" \
  --aux-address "linuxsrv=10.10.20.13" \
  --aux-address "fw1-lan=10.10.20.252" \
  --aux-address "fw2-lan=10.10.20.253" \
  -o parent=br-lan

create_network lab-cloud -d macvlan \
  --subnet=10.10.10.0/24 --gateway=10.10.10.1 \
  --aux-address "fw1-wan=10.10.10.11" \
  --aux-address "fw2-wan=10.10.10.12" \
  --aux-address "wan-vip=10.10.10.254" \
  -o parent=br-cloud

if [[ "$APPLY" == "1" ]]; then
  docker network inspect --format '{{.Name}}: {{.Id}} ({{range .IPAM.Config}}{{.Subnet}} gw {{.Gateway}}{{end}})' lab-lan lab-cloud
  echo "Verify: docker network inspect lab-lan lab-cloud"
else
  echo "Check mode only — nothing was created."
fi
