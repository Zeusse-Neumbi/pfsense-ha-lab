#!/usr/bin/env bash
# Load the lab host NAT rules and keep the host FORWARD path permissive for
# the cloud segment.
#
# Installed to /etc/pfsense-ha-lab/cloud-nat-load.sh (0755) and invoked by
# pfsense-ha-lab-nat.service: ExecStart/ExecReload run it with no argument,
# ExecStop runs it with --cleanup.
#
# NAT is enforced only by iptables-nft nat POSTROUTING: RETURN for intra-lab
# and multicast destinations, then explicit SNAT --to-source <uplink IPv4>
# for the lab source 10.10.10.0/24, never by interface. The uplink IPv4 is
# the source of the current default route (ip -4 route get 1.1.1.1), derived
# on every load/reload so a new DHCP lease replaces the old SNAT source; the
# NetworkManager dispatcher installed alongside this script reloads the
# service when the uplink comes up or changes. MASQUERADE is deliberately
# not used: its route/interface source selection failed on the bridge/vnet
# ingress path, where its counter incremented for VM traffic while the wire
# source stayed 10.10.10.11, whereas container/locally generated
# 10.10.10.0/24 traffic was translated (issue #108). A native inet
# postrouting chain in table inet labnat could also shadow iptables-nft for
# VM egress; the nft table now provides forward accepts and diagnostic
# counters only, and load refuses it if a postrouting chain reappears, so
# there is one NAT path.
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
IP_BIN="${IP_BIN:-ip}"
NFT_FILE="${NFT_FILE:-/etc/pfsense-ha-lab/cloud-nat.nft}"
IPT_WAIT=5
LAB_SUBNET="10.10.10.0/24"
# Uplink IPv4 for SNAT --to-source. LAB_UPLINK_IP overrides the default-route
# lookup (tests); it is revalidated like the derived value.
SNAT_IP="${LAB_UPLINK_IP:-}"

usage() {
  cat <<'EOF'
Usage: cloud-nat-load.sh [--cleanup | --help]

No argument: validate and load /etc/pfsense-ha-lab/cloud-nat.nft
  (nftables table inet labnat: forward accepts/counters only, no NAT;
  transactional), then ensure the iptables filter FORWARD ACCEPT rules
  for 10.10.10.0/24 lab traffic (outbound to non-lab destinations, and
  established return) and the iptables-nft nat POSTROUTING rules (RETURN
  for intra-lab and multicast destinations, then SNAT --to-source of the
  current default-route uplink IPv4), which are the sole NAT path.
--cleanup: delete exactly those FORWARD and nat rules (every copy,
  including any SNAT left from an old uplink lease and any legacy
  MASQUERADE) and table inet labnat.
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

# True for a dotted-quad IPv4 address with every octet in 0..255.
is_ipv4() {
  local value="$1" octet
  local -a octets
  [[ "$value" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || return 1
  IFS=. read -r -a octets <<< "$value"
  for octet in "${octets[@]}"; do
    ((10#$octet <= 255)) || return 1
  done
}

# Resolve SNAT_IP once per run: LAB_UPLINK_IP when set, otherwise the source
# address of the current default route. Fail with an actionable message when
# the uplink cannot be determined: a stale SNAT source would silently break
# egress after a DHCP lease change.
resolve_snat_ip() {
  local ip=""
  if [[ -n "$SNAT_IP" ]]; then
    ip="$SNAT_IP"
  elif command -v "$IP_BIN" >/dev/null 2>&1; then
    ip="$("$IP_BIN" -4 route get 1.1.1.1 2>/dev/null |
      awk '{for (i = 1; i <= NF; i++) if ($i == "src") {print $(i + 1); exit}}')" || ip=""
  fi
  if ! is_ipv4 "$ip"; then
    echo "error: cannot determine the uplink IPv4 for SNAT (got: '${ip:-none}');" >&2
    echo "  check 'ip -4 route get 1.1.1.1' or set LAB_UPLINK_IP" >&2
    exit 1
  fi
  SNAT_IP="$ip"
}

# Print our own nat POSTROUTING rules in chain order, one per line: both
# RETURN guards, any lab SNAT (whatever --to-source, so an old lease is
# included), and any generic lab MASQUERADE left by an older loader.
owned_nat_lines() {
  iptnat -S POSTROUTING | awk -v subnet="$LAB_SUBNET" '
    $1 == "-A" && $2 == "POSTROUTING" {
      if ($0 ~ ("-s " subnet " -d " subnet " -j RETURN$") ||
          $0 ~ ("-s " subnet " -d 224\\.0\\.0\\.0/4 -j RETURN$") ||
          $0 ~ ("-s " subnet " -j MASQUERADE$") ||
          $0 ~ ("-s " subnet " -j SNAT --to-source ")) print
    }'
}

# Delete one rule printed by `iptables -t nat -S` (e.g.
# "-A POSTROUTING -s ... -j SNAT --to-source ...").
delete_nat_line() {
  local line="$1"
  local -a rule
  read -r -a rule <<< "${line#-A POSTROUTING }"
  iptnat -D POSTROUTING "${rule[@]}"
  echo "iptables nat POSTROUTING rule deleted: ${rule[*]}"
}

# The desired nat POSTROUTING sequence, in order.
desired_nat_lines() {
  printf '%s\n' \
    "-A POSTROUTING -s $LAB_SUBNET -d $LAB_SUBNET -j RETURN" \
    "-A POSTROUTING -s $LAB_SUBNET -d 224.0.0.0/4 -j RETURN" \
    "-A POSTROUTING -s $LAB_SUBNET -j SNAT --to-source $SNAT_IP"
}

# Ensure nat POSTROUTING is exactly, in this order and at the top:
# intra-lab RETURN, multicast RETURN, explicit SNAT to the current uplink
# IPv4. Stale SNAT (old lease), generic MASQUERADE (pre-SNAT loader),
# duplicates or a wrong order are all replaced: every owned rule is deleted
# and the desired ones are inserted in reverse at position 1, so a fresh load
# ends as lab RETURN, multicast RETURN, SNAT, <pre-existing rules>. When the
# desired sequence is already present this is a no-op, so recurring reloads
# (e.g. the NetworkManager dispatcher) do not churn the rule counters.
ensure_nat_rules() {
  resolve_snat_ip
  local -a desired actual rule
  local line i same=1
  mapfile -t desired < <(desired_nat_lines)
  mapfile -t actual < <(owned_nat_lines)

  if [[ "${#actual[@]}" -eq "${#desired[@]}" ]]; then
    for i in "${!desired[@]}"; do
      if [[ "${actual[$i]}" != "${desired[$i]}" ]]; then
        same=0
        break
      fi
    done
    if [[ "$same" -eq 1 ]]; then
      echo "iptables nat POSTROUTING lab rules already present (SNAT --to-source $SNAT_IP)"
      return 0
    fi
  fi

  for line in "${actual[@]}"; do
    delete_nat_line "$line"
  done
  i=${#desired[@]}
  while [[ "$i" -gt 0 ]]; do
    i=$((i - 1))
    read -r -a rule <<< "${desired[$i]#-A POSTROUTING }"
    iptnat -I POSTROUTING 1 "${rule[@]}"
    echo "iptables nat POSTROUTING rule inserted: ${rule[*]}"
  done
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
  local line
  # Removes every owned copy: both RETURNs, every lab SNAT regardless of
  # --to-source (old leases), and any legacy generic MASQUERADE.
  while IFS= read -r line; do
    delete_nat_line "$line"
  done < <(owned_nat_lines)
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
