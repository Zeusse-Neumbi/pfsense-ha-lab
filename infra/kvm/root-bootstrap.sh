#!/usr/bin/env bash
# Single reviewed root entrypoint for one-time host bootstrap of the
# pfSense HA lab (M1, issues #9 and #12).
#
# This exact no-argument script path is the only command allowed via the
# scoped passwordless sudoers drop-in /etc/sudoers.d/90-pfsense-ha-lab
# (no blanket passwordless grant). It therefore refuses any argument, so the
# passwordless invocation can never be steered into other behaviour.
#
# Run exactly once (and safely re-runnable afterwards) as:
#   sudo "/home/nkz/Projects/Projet SSR/pfsense-ha-lab/infra/kvm/root-bootstrap.sh"
#
# It installs missing host packages, applies the persistent lab network
# via host-bridges.sh --apply, persists IP forwarding and disables the
# bridge-netfilter calls (br_netfilter double-traverses bridge->macvlan
# cloud-shim frames, binding NAT to the bridged pass so VM egress leaves
# un-SNATed, #108), installs/enables the host NAT service via
# cloud-nat.sh --apply (nftables table inet labnat,
# pfsense-ha-lab-nat.service), and verifies the result.
set -euo pipefail

LOG_FILE="/var/log/pfsense-ha-lab-bootstrap.log"
SYSCTL_FILE="/etc/sysctl.d/99-pfsense-ha-lab.conf"
MODULES_LOAD_FILE="/etc/modules-load.d/pfsense-ha-lab.conf"
BRIDGE_NF_SYSCTLS=(
  net.bridge.bridge-nf-call-iptables
  net.bridge.bridge-nf-call-ip6tables
  net.bridge.bridge-nf-call-arptables
)

PACKAGES=(
  qemu-system-x86
  qemu-utils
  libvirt-daemon-system
  libvirt-clients
  virtinst
  bridge-utils
  nftables
  iptables
  iptables-persistent
  netfilter-persistent
  jq
  sshpass
  shellcheck
  xorriso
  dvd+rw-tools
  python3-requests
  python3-paramiko
  python3-pexpect
  tcpdump
  conntrack
  tshark
  iperf3
  network-manager
  iproute2
  procps
  util-linux
  debconf
)

usage() {
  cat <<EOF
Usage: sudo "$0"
No arguments are accepted: this script is the single passwordless-sudo
entrypoint (/etc/sudoers.d/90-pfsense-ha-lab) and must refuse every
argument so it cannot be steered into other behaviour.
Log file: $LOG_FILE
EOF
}

ensure_packages() {
  local -a missing=()
  local pkg status
  for pkg in "${PACKAGES[@]}"; do
    status="$(dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null || true)"
    if [[ "$status" != *"install ok installed"* ]]; then
      missing+=("$pkg")
    fi
  done

  if [[ "${#missing[@]}" -eq 0 ]]; then
    echo "==> All required host packages are already installed; skipping apt-get update/install."
    return 0
  fi

  echo "==> Missing host packages: ${missing[*]}"
  export DEBIAN_FRONTEND=noninteractive
  # Preseed so iptables-persistent (and its netfilter-persistent helper)
  # never prompts during the non-interactive install.
  if command -v debconf-set-selections >/dev/null 2>&1; then
    printf '%s\n' \
      "iptables-persistent iptables-persistent/autosave_v4 boolean true" \
      "iptables-persistent iptables-persistent/autosave_v6 boolean true" \
      | debconf-set-selections
  else
    echo "WARNING: debconf-set-selections not found; relying on DEBIAN_FRONTEND=noninteractive only." >&2
  fi
  # apt-get update can fail on unrelated/broken third-party sources even
  # though the packages are still installable from the existing lists, so
  # only warn; the install below fails loudly if it truly cannot proceed.
  if ! apt-get update; then
    echo "WARNING: apt-get update failed (possibly unrelated/broken apt sources); attempting install from existing package lists." >&2
  fi
  apt-get install -y "${missing[@]}" || {
    echo "ERROR: apt-get install failed; fix the apt sources above and re-run." >&2
    return 1
  }
}

apply_forwarding() {
  local key
  local -a sysctl_args=(net.ipv4.ip_forward=1)
  {
    printf 'net.ipv4.ip_forward=1\n'
    for key in "${BRIDGE_NF_SYSCTLS[@]}"; do
      printf '%s=0\n' "$key"
    done
  } > "$SYSCTL_FILE"
  chmod 0644 "$SYSCTL_FILE"
  printf 'br_netfilter\n' > "$MODULES_LOAD_FILE"
  chmod 0644 "$MODULES_LOAD_FILE"
  modprobe br_netfilter
  for key in "${BRIDGE_NF_SYSCTLS[@]}"; do
    sysctl_args+=("$key=0")
  done
  sysctl -w "${sysctl_args[@]}"
  echo "==> Persisted net.ipv4.ip_forward=1 and bridge-netfilter disabled in $SYSCTL_FILE (+ $MODULES_LOAD_FILE)"
}

verify_network() {
  local failures=0
  local dev value

  for dev in br-lan br-sync br-cloud; do
    if ! ip link show dev "$dev" >/dev/null 2>&1; then
      echo "FAIL: bridge $dev does not exist" >&2
      failures=$((failures + 1))
    fi
  done

  if ! ip -4 -br addr show dev lan-shim 2>/dev/null | grep -qF '10.10.20.2/24'; then
    echo "FAIL: lan-shim does not have 10.10.20.2/24" >&2
    failures=$((failures + 1))
  fi
  if ! ip -4 -br addr show dev cloud-shim 2>/dev/null | grep -qF '10.10.10.1/24'; then
    echo "FAIL: cloud-shim does not have 10.10.10.1/24" >&2
    failures=$((failures + 1))
  fi
  if ip -4 addr show dev br-sync 2>/dev/null | grep -q 'inet '; then
    echo "FAIL: br-sync must have no IPv4 address" >&2
    failures=$((failures + 1))
  fi

  value="$(sysctl -n net.ipv4.ip_forward 2>/dev/null || true)"
  value="${value//[[:space:]]/}"
  if [[ "$value" != "1" ]]; then
    echo "FAIL: sysctl net.ipv4.ip_forward is not 1 (got: ${value:-missing})" >&2
    failures=$((failures + 1))
  fi
  if ! grep -Fxq 'net.ipv4.ip_forward=1' "$SYSCTL_FILE" 2>/dev/null; then
    echo "FAIL: persisted forwarding line missing in $SYSCTL_FILE" >&2
    failures=$((failures + 1))
  fi
  for key in "${BRIDGE_NF_SYSCTLS[@]}"; do
    value="$(sysctl -n "$key" 2>/dev/null || true)"
    value="${value//[[:space:]]/}"
    if [[ "$value" != "0" ]]; then
      echo "FAIL: sysctl $key is not 0 (got: ${value:-missing})" >&2
      failures=$((failures + 1))
    fi
    if ! grep -Fxq "$key=0" "$SYSCTL_FILE" 2>/dev/null; then
      echo "FAIL: persisted '$key=0' line missing in $SYSCTL_FILE" >&2
      failures=$((failures + 1))
    fi
  done
  if ! grep -Fxq 'br_netfilter' "$MODULES_LOAD_FILE" 2>/dev/null; then
    echo "FAIL: 'br_netfilter' line missing in $MODULES_LOAD_FILE" >&2
    failures=$((failures + 1))
  fi

  if [[ "$failures" -ne 0 ]]; then
    echo "Verification FAILED ($failures check(s))" >&2
    return 1
  fi
  echo "==> Verification OK: bridges/shims present, br-sync address-free, forwarding on, bridge-netfilter calls off."
}

# Best-effort, bounded packet capture on the cloud shim and the Wi-Fi
# uplink, run concurrently for at most 3 seconds / 20 packets each.
# Never fails the bootstrap: absent tools, interfaces or timeout/tcpdump
# exit statuses are all tolerated (set -e safe).
diagnose_packet_sample() {
  local iface pid
  local -a ifaces=(cloud-shim wlp0s20f3) pids=()

  echo "--- packet snapshot (3s, max 20 packets per interface) ---"
  if ! command -v tcpdump >/dev/null 2>&1 || ! command -v timeout >/dev/null 2>&1; then
    echo "(tcpdump or timeout not installed; skipping packet snapshot)"
    echo "--- end packet snapshot ---"
    return 0
  fi
  for iface in "${ifaces[@]}"; do
    # Prefix every line (packets and tcpdump stderr alike) with the
    # interface name: both captures share stdout, and sed -u keeps the
    # output unbuffered so nothing is held back until timeout exits.
    timeout 3 tcpdump -nn -l -i "$iface" -c 20 2>&1 |
      sed -u "s/^/[$iface] /" &
    pids+=("$!")
  done
  for pid in "${pids[@]}"; do
    wait "$pid" || true
  done
  echo "--- end packet snapshot ---"
}

# Read-only snapshot of host netfilter/NAT/forwarding state. It never
# writes anything: every probe is best-effort (|| true) so a missing tool
# or unreadable file cannot abort the bootstrap.
diagnose_firewall() {
  local key

  echo
  echo "=================================================================="
  echo "==> Host firewall/network diagnostic snapshot (read-only, no changes)"
  echo "    timestamp: $(date -Is)"
  echo "    id -u: $(id -u)"
  echo "    uname: $(uname -a)"
  echo "=================================================================="

  echo "--- ip link / addr / route / rule ---"
  ip -br link 2>&1 || true
  ip -br addr 2>&1 || true
  ip route 2>&1 || true
  ip rule 2>&1 || true

  echo "--- sysctl: forwarding, bridge-netfilter and rp_filter ---"
  for key in \
    net.ipv4.ip_forward \
    net.bridge.bridge-nf-call-iptables \
    net.bridge.bridge-nf-call-ip6tables \
    net.bridge.bridge-nf-call-arptables \
    net.ipv4.conf.all.rp_filter \
    net.ipv4.conf.wlp0s20f3.rp_filter \
    net.ipv4.conf.cloud-shim.rp_filter \
    net.ipv4.conf.br-cloud.rp_filter; do
    printf '%s = %s\n' "$key" "$(sysctl -n "$key" 2>/dev/null || true)"
  done

  echo "--- nftables ruleset ---"
  nft list ruleset 2>&1 || true

  echo "--- iptables / ip6tables ---"
  iptables-save 2>&1 || true
  ip6tables-save 2>&1 || true

  echo "--- ufw ---"
  ufw status verbose 2>&1 || true

  echo "--- conntrack (first 20 entries) ---"
  if command -v conntrack >/dev/null 2>&1; then
    conntrack -L 2>/dev/null | head -20 || true
  elif [[ -r /proc/net/nf_conntrack ]]; then
    head -20 /proc/net/nf_conntrack 2>/dev/null || true
  else
    echo "(no conntrack tool and no readable /proc/net/nf_conntrack)"
  fi

  diagnose_packet_sample

  echo "--- services: docker ufw nftables pfsense-ha-lab-nat ---"
  systemctl is-active docker ufw nftables pfsense-ha-lab-nat 2>&1 || true

  echo "--- tool versions / libvirt networks ---"
  iptables -V 2>&1 || true
  nft --version 2>&1 || true
  virsh net-list --all 2>&1 || true

  echo "==> End of firewall/network diagnostic snapshot"
  echo "=================================================================="
}

main() {
  echo "=================================================================="
  echo "pfsense-ha-lab root bootstrap starting at $(date -Is) (EUID=$EUID)"
  echo "=================================================================="

  ensure_packages

  echo "==> Applying persistent lab network via host-bridges.sh --apply"
  LAB_CONFIRM=YES "$(dirname "$0")/host-bridges.sh" --apply

  echo "==> Applying sysctl IP forwarding and bridge-netfilter disable (already persisted by host-bridges.sh)"
  apply_forwarding

  echo "==> Verifying host network state"
  verify_network

  echo "==> Installing and applying persistent host NAT (pfsense-ha-lab-nat.service)"
  LAB_CONFIRM=YES "$(dirname "$0")/cloud-nat.sh" --apply

  echo "==> Capturing read-only firewall/network diagnostic snapshot"
  diagnose_firewall

  echo "=================================================================="
  echo "Bootstrap summary:"
  echo "  - Required host packages: present"
  echo "  - Persistent NetworkManager profiles: lab-br-lan, lab-br-sync,"
  echo "    lab-br-cloud, lab-lan-shim, lab-cloud-shim (autoconnect yes)"
  echo "  - IP forwarding: enabled; bridge-netfilter calls disabled, both"
  echo "    persisted in $SYSCTL_FILE (br_netfilter in"
  echo "    $MODULES_LOAD_FILE)"
  echo "  - Host NAT: 10.10.10.0/24 SNATed to the uplink IPv4 and persisted"
  echo "    by pfsense-ha-lab-nat.service (table inet labnat, cloud-nat.nft)"
  echo "    plus idempotent iptables FORWARD ACCEPT rules for cloud-shim;"
  echo "    the 90-pfsense-ha-lab-nat dispatcher reloads it on uplink changes"
  echo "  - Log: $LOG_FILE"
  echo "  - Reboot persistence: NetworkManager autoconnect + sysctl.d +"
  echo "    pfsense-ha-lab-nat.service; re-verify after reboot (see docs"
  echo "    runbook host-network)."
  echo "=================================================================="
  echo "Done. Safe to re-run."
}

# Refuse every argument before anything privileged or logged happens.
if [[ $# -ne 0 ]]; then
  echo "error: root-bootstrap.sh accepts no arguments (got: $*)" >&2
  usage >&2
  exit 2
fi
if [[ "$EUID" -ne 0 ]]; then
  echo "error: must run as root (EUID 0). Run exactly:" >&2
  echo "  sudo \"$0\"" >&2
  exit 1
fi

# Serialize concurrent runs: apt/NetworkManager races are avoided by
# holding an exclusive non-blocking flock for the whole bootstrap.
# host-bridges.sh --apply (called below) sees PFSENSE_HA_LAB_LOCK_HELD=1
# and therefore does not try to re-acquire the same lock (re-entry safe),
# while a standalone host-bridges.sh --apply acquires it itself.
if ! command -v flock >/dev/null 2>&1; then
  echo "error: flock not found (package util-linux); refusing to run unlocked" >&2
  exit 1
fi
exec 9>"/run/lock/pfsense-ha-lab.lock"
if ! flock -n 9; then
  echo "error: another pfsense-ha-lab bootstrap/host-bridges run holds /run/lock/pfsense-ha-lab.lock; refusing to run concurrently" >&2
  exit 1
fi
export PFSENSE_HA_LAB_LOCK_HELD=1

main | tee -a "$LOG_FILE"
exit "${PIPESTATUS[0]}"
