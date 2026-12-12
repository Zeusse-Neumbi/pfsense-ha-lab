#!/usr/bin/env bash
# External macvlan networks for the lab containers.
#
# SAFE BY DEFAULT: prints the commands only. Apply in Phase 4 after review:
#   LAB_CONFIRM=YES ./create-networks.sh --apply
#
# lab-lan   parent=br-lan    gw=10.10.20.254 (CARP VIP)  reserved: shim/fw/vip/containers
# lab-cloud parent=br-cloud  gw=10.10.10.1   (cloud-shim) reserved: gw/fw vip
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

run docker network create -d macvlan \
  --subnet=10.10.20.0/24 --gateway=10.10.20.254 \
  --aux-addresses \
    "lan-shim=10.10.20.2" \
    "web=10.10.20.10" \
    "dns=10.10.20.11" \
    "syslog=10.10.20.12" \
    "linuxsrv=10.10.20.13" \
    "elastic=10.10.20.14" \
    "client=10.10.20.100" \
    "kali=10.10.20.101" \
    "fw1-lan=10.10.20.252" \
    "fw2-lan=10.10.20.253" \
    "lan-vip=10.10.20.254" \
  -o parent=br-lan lab-lan

run docker network create -d macvlan \
  --subnet=10.10.10.0/24 --gateway=10.10.10.1 \
  --aux-addresses \
    "cloud-gw=10.10.10.1" \
    "fw1-wan=10.10.10.11" \
    "fw2-wan=10.10.10.12" \
    "wan-vip=10.10.10.254" \
  -o parent=br-cloud lab-cloud

if [[ "$APPLY" == "1" ]]; then
  echo "Verify: docker network inspect lab-lan lab-cloud"
else
  echo "Check mode only — nothing was created."
fi
