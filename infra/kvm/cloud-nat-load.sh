#!/usr/bin/env bash
# Load the lab host NAT rules and keep the host FORWARD path permissive for
# the cloud segment.
#
# Installed to /etc/pfsense-ha-lab/cloud-nat-load.sh (0755) and invoked by
# pfsense-ha-lab-nat.service: ExecStart/ExecReload run it with no argument,
# ExecStop runs it with --cleanup.
#
# NAT masquerade is enforced only by iptables-nft nat POSTROUTING (RETURN for
# intra-lab and multicast destinations, then MASQUERADE for the lab source
# 10.10.10.0/24), never by interface. A native inet nat chain in table
# inet labnat took precedence over that iptables-nft rule for VM-originated
# egress: its counter incremented while packets left the uplink untranslated,
# and the iptables-nft MASQUERADE counter stayed at zero (issue #108). The nft
# table now provides forward accepts and diagnostic counters only; load
# refuses it if a postrouting chain reappears, so there is one NAT path.
#
# It never flushes or rewrites Docker/libvirt/UFW chains. For the iptables
# filter FORWARD chain (which may have policy DROP) it only checks (-C) and,
# when absent, inserts (-I FORWARD 1) its own ACCEPT rules. The accepts are
# scoped by the lab subnet 10.10.10.0/24 and destination, never by
# ingress/egress interface: VM packets can reach the forward hook through a
# bridge/vnet netfilter path whose interface names did not match (issue #108).
# Outbound is lab source -> non-lab destination; return is lab destination
# in conntrack state ESTABLISHED,RELATED.
#
# Rerun/reload after Docker, libvirt or UFW rewrites FORWARD or nat rules if
# ours are lost.
set -euo pipefail

# Paths are fixed in production; the environment overrides exist only so the
# loader can be exercised with stubs in an unprivileged namespace.
NFT="${NFT:-/usr/sbin/nft}"
IPTABLES="${IPTABLES:-/usr/sbin/iptables}"
NFT_FILE="${NFT_FILE:-/etc/pfsense-ha-lab/cloud-nat.nft}"
IPT_WAIT=5

usage() {
  cat <<'EOF'
Usage: cloud-nat-load.sh [--cleanup | --help]

No argument: validate and load /etc/pfsense-ha-lab/cloud-nat.nft
  (nftables table inet labnat: forward accepts/counters only, no NAT;
  transactional), then ensure the iptables filter FORWARD ACCEPT rules
  for 10.10.10.0/24 lab traffic (outbound to non-lab destinations, and
  established return) and the iptables-nft nat POSTROUTING rules (RETURN
  for intra-lab and multicast destinations, then MASQUERADE for the lab
  source), which are the sole masquerade path.
--cleanup: delete exactly those FORWARD and nat rules (every copy)
  and table inet labnat.
--help:    show this help.
Run as root; the pfsense-ha-lab-nat.service unit is the normal caller.
EOF
}

ipt() {
  "$IPTABLES" -w "$IPT_WAIT" "$@"
}

iptnat() {
  "$IPTABLES" -w "$IPT_WAIT" -t nat "$@"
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

# Apply ACTION (ensure_rule/remove_rule) to every lab FORWARD rule.
each_forward_rule() {
  local action="$1"
  "$action" -s 10.10.10.0/24 ! -d 10.10.10.0/24 -j ACCEPT
  "$action" -d 10.10.10.0/24 -m conntrack --ctstate "ESTABLISHED,RELATED" -j ACCEPT
}

# Add RULE to nat POSTROUTING only when `iptables -t nat -C` says it is absent.
ensure_nat_rule() {
  local -a rule=("$@")
  if iptnat -C POSTROUTING "${rule[@]}" 2>/dev/null; then
    echo "iptables nat POSTROUTING rule already present: ${rule[*]}"
  else
    iptnat -I POSTROUTING 1 "${rule[@]}"
    echo "iptables nat POSTROUTING rule inserted: ${rule[*]}"
  fi
}

# Remove every copy of RULE from nat POSTROUTING (duplicates included).
remove_nat_rule() {
  local -a rule=("$@")
  while iptnat -C POSTROUTING "${rule[@]}" 2>/dev/null; do
    iptnat -D POSTROUTING "${rule[@]}"
  done
}

# Apply ACTION (ensure_nat_rule/remove_nat_rule) to every lab nat rule.
# Removal order does not matter; the ensure order is handled below.
each_nat_rule() {
  local action="$1"
  "$action" -s 10.10.10.0/24 -d 10.10.10.0/24 -j RETURN
  "$action" -s 10.10.10.0/24 -d 224.0.0.0/4 -j RETURN
  "$action" -s 10.10.10.0/24 -j MASQUERADE
}

# Ensure the nat POSTROUTING rules with both RETURN rules above MASQUERADE.
# The MASQUERADE is inserted first at position 1, then the multicast RETURN,
# then the intra-lab RETURN, so a fresh insertion ends up as
# intra-lab RETURN, multicast RETURN, MASQUERADE, <pre-existing rules>.
# When the MASQUERADE is missing but a RETURN survives from an older run, the
# RETURNs are removed first so the re-inserted MASQUERADE cannot land above
# them. Rules later inserted manually at position 1 would sit above ours:
# re-run the loader (systemctl reload) if that matters.
ensure_nat_rules() {
  local -a masq=(-s 10.10.10.0/24 -j MASQUERADE)
  local -a mcast_return=(-s 10.10.10.0/24 -d 224.0.0.0/4 -j RETURN)
  local -a lab_return=(-s 10.10.10.0/24 -d 10.10.10.0/24 -j RETURN)

  if ! iptnat -C POSTROUTING "${masq[@]}" 2>/dev/null; then
    remove_nat_rule "${mcast_return[@]}"
    remove_nat_rule "${lab_return[@]}"
  fi
  ensure_nat_rule "${masq[@]}"
  ensure_nat_rule "${mcast_return[@]}"
  ensure_nat_rule "${lab_return[@]}"
}

load() {
  if [[ ! -r "$NFT_FILE" ]]; then
    echo "error: cannot read $NFT_FILE" >&2
    exit 1
  fi
  "$NFT" -c -f "$NFT_FILE"
  "$NFT" -f "$NFT_FILE"
  # NAT lives in iptables-nft only; a native postrouting chain here would
  # shadow it for VM egress (issue #108), so refuse to keep it loaded.
  if "$NFT" list table inet labnat 2>/dev/null | grep -q 'hook postrouting'; then
    "$NFT" delete table inet labnat
    echo "error: $NFT_FILE must not define a postrouting chain; NAT is iptables-nft only" >&2
    exit 1
  fi
  ensure_nat_rules
  each_forward_rule ensure_rule
}

cleanup() {
  each_nat_rule remove_nat_rule
  each_forward_rule remove_rule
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
