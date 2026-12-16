#!/usr/bin/env bash
# Load the lab host NAT rules and keep the host FORWARD path permissive for
# the cloud segment.
#
# Installed to /etc/pfsense-ha-lab/cloud-nat-load.sh (0755) and invoked by
# pfsense-ha-lab-nat.service: ExecStart/ExecReload run it with no argument,
# ExecStop runs it with --cleanup.
#
# It never flushes or rewrites Docker/libvirt/UFW chains. For the iptables
# filter FORWARD chain (which may have policy DROP) it only checks (-C) and,
# when absent, inserts (-I FORWARD 1) its own two ACCEPT rules.
#
# Rerun/reload after Docker, libvirt or UFW rewrites FORWARD rules if the
# accepts are lost.
set -euo pipefail

# Paths are fixed in production; the environment overrides exist only so the
# loader can be exercised with stubs in an unprivileged namespace.
NFT="${NFT:-/usr/sbin/nft}"
IPTABLES="${IPTABLES:-/usr/sbin/iptables}"
NFT_FILE="${NFT_FILE:-/etc/pfsense-ha-lab/cloud-nat.nft}"
IPT_WAIT=5

RULE_OUT=(-i cloud-shim ! -o br-cloud -j ACCEPT)
RULE_RET=(-o cloud-shim -m conntrack --ctstate "ESTABLISHED,RELATED" -j ACCEPT)

usage() {
  cat <<'EOF'
Usage: cloud-nat-load.sh [--cleanup | --help]

No argument: validate and load /etc/pfsense-ha-lab/cloud-nat.nft
  (nftables table inet labnat, transactional), then ensure the two
  iptables filter FORWARD ACCEPT rules for cloud-shim traffic.
--cleanup: delete exactly those FORWARD rules (while present) and
  table inet labnat.
--help:    show this help.
Run as root; the pfsense-ha-lab-nat.service unit is the normal caller.
EOF
}

ipt() {
  "$IPTABLES" -w "$IPT_WAIT" "$@"
}

# Add RULE to FORWARD only when `iptables -C` says it is absent.
ensure_rule() {
  local -a rule=("$@")
  if ipt -C FORWARD "${rule[@]}" 2>/dev/null; then
    echo "iptables FORWARD rule already present: ${rule[*]}"
  else
    ipt -I FORWARD 1 "${rule[@]}"
    echo "iptables FORWARD rule inserted: ${rule[*]}"
  fi
}

# Remove every copy of RULE (duplicates from older runs included).
remove_rule() {
  local -a rule=("$@")
  while ipt -C FORWARD "${rule[@]}" 2>/dev/null; do
    ipt -D FORWARD "${rule[@]}"
  done
}

load() {
  if [[ ! -r "$NFT_FILE" ]]; then
    echo "error: cannot read $NFT_FILE" >&2
    exit 1
  fi
  "$NFT" -c -f "$NFT_FILE"
  "$NFT" -f "$NFT_FILE"
  ensure_rule "${RULE_OUT[@]}"
  ensure_rule "${RULE_RET[@]}"
}

cleanup() {
  remove_rule "${RULE_OUT[@]}"
  remove_rule "${RULE_RET[@]}"
  if "$NFT" list table inet labnat >/dev/null 2>&1; then
    "$NFT" delete table inet labnat
  fi
}

main() {
  if [[ "$EUID" -ne 0 ]]; then
    echo "error: must run as root (EUID 0)" >&2
    exit 1
  fi
  local cmd
  for cmd in "$NFT" "$IPTABLES"; do
    if [[ ! -x "$cmd" ]]; then
      echo "error: required executable not found: $cmd" >&2
      exit 1
    fi
  done

  case "${1:-}" in
    "")
      load
      ;;
    --cleanup)
      cleanup
      ;;
    --help | -h)
      usage
      ;;
    *)
      printf 'error: unknown argument: %s\n' "$1" >&2
      usage >&2
      exit 2
      ;;
  esac
}

if [[ $# -gt 1 ]]; then
  echo "error: too many arguments" >&2
  usage >&2
  exit 2
fi
main "$@"
