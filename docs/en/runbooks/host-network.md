# Runbook — Persistent host network (bridges & shims)

How the lab's host-side network (`br-lan`, `br-sync`, `br-cloud`,
`lan-shim`, `cloud-shim`) became reboot-persistent in M1 (issues #9 and
#12), how to apply it once, how to verify it, and how to tear it down.

## Architecture

The host runs Ubuntu 24.04 with NetworkManager active (systemd-networkd
inactive), so NetworkManager connection profiles are the persistence
mechanism. `host-bridges.sh` creates/updates them with
`autoconnect yes`; NetworkManager recreates the devices at boot.

| NM profile | Device | Type | Settings |
|---|---|---|---|
| `lab-br-lan` | `br-lan` | bridge | STP off, multicast snooping off, `ipv4.method disabled`, `ipv6.method disabled` |
| `lab-br-sync` | `br-sync` | bridge | STP off, multicast snooping off, IPv4/IPv6 disabled — **never a host address/interface** |
| `lab-br-cloud` | `br-cloud` | bridge | STP off, multicast snooping off, `ipv4.method disabled`, `ipv6.method disabled` |
| `lab-lan-shim` | `lan-shim` | macvlan on `br-lan`, mode `bridge`, `tap no` | static `10.10.20.2/24` |
| `lab-cloud-shim` | `cloud-shim` | macvlan on `br-cloud`, mode `bridge`, `tap no` | static `10.10.10.1/24` |

- STP off avoids port-blocking delays when the VMs start.
- Multicast snooping **off** is mandatory on the LAN bridge (and applied
  to all lab bridges): snooping without a querier/router port can filter
  CARP multicast `224.0.0.18`, breaking HA.
- The pfSense NICs attach to the bridges as libvirt `type='bridge'`
  (WAN→`br-cloud`, LAN→`br-lan`, SYNC→`br-sync`; see the domain
  templates).
- The same sysctl file persists `net.ipv4.ip_forward=1` **and** disables
  the bridge-netfilter calls
  (`net.bridge.bridge-nf-call-{iptables,ip6tables,arptables}=0`), and
  `/etc/modules-load.d/pfsense-ha-lab.conf` loads `br_netfilter` at boot
  (systemd-modules-load runs before systemd-sysctl, so the bridge
  sysctls exist to be set). Bridge-netfilter calls are off because
  br_netfilter makes a bridge→macvlan cloud-shim frame traverse netfilter
  twice — a bridged pass, then the real routed pass: conntrack/NAT binds
  to the bridged pass and the routed packet leaves the uplink un-SNATed
  (#108).
- This runbook covers link/address persistence. Host NAT for the cloud
  segment is applied separately by `pfsense-ha-lab-nat.service`
  (`cloud-nat.nft` + `cloud-nat-load.sh`), which
  `root-bootstrap.sh` installs and enables via
  `LAB_CONFIRM=YES cloud-nat.sh --apply`. Rules are scoped by the lab
  source subnet `10.10.10.0/24` and a non-lab destination, never by
  ingress/egress interface. Intra-lab destinations (`10.10.10.0/24`) and
  multicast (`224.0.0.0/4`) are excluded from NAT by iptables-nft nat
  POSTROUTING, the sole NAT path: RETURN guards, then explicit SNAT
  `--to-source` of the current default-route uplink IPv4
  (`ip -4 route get 1.1.1.1`) for `10.10.10.0/24`. The NetworkManager
  dispatcher `90-pfsense-ha-lab-nat` reloads the unit on uplink `up`,
  `dhcp4-change` or `connectivity-change`, so a new DHCP lease replaces
  the old SNAT source. The loader re-asserts `bridge-nf-call-*=0` on
  every load/reload, which was verified live to restore VM egress
  (ping, TCP and DNS from FW1/FW2). The nft table provides forward
  accepts and diagnostic counters only (`nft list table inet labnat`,
  #108). This is a lab-controlled RFC1918 subnet only. The unit also
  idempotently ensures iptables FORWARD ACCEPT rules (outbound to
  non-lab destinations, established return) keyed on the same subnet, so
  the design works even when the FORWARD policy is DROP; no chain is
  flushed or rewritten.

```
fw1/fw2 virtio NICs ── br-cloud ── cloud-shim 10.10.10.1 (host NAT)
                  └── br-lan   ── lan-shim   10.10.20.2 (host mgmt)
                  └── br-sync  ── (no host interface at all)
```

## One-time application (the only passwordless-sudo command)

```bash
sudo "/home/nkz/Projects/Projet SSR/pfsense-ha-lab/infra/kvm/root-bootstrap.sh"
```

Run it with **no arguments**. That exact script path is the single entry
in the scoped sudoers drop-in `/etc/sudoers.d/90-pfsense-ha-lab`
(documented here, installed once by hand as root):

```
nkz ALL=(root) NOPASSWD: "/home/nkz/Projects/Projet SSR/pfsense-ha-lab/infra/kvm/root-bootstrap.sh" ""
```

The trailing `""` is load-bearing: in sudoers it restricts the
command to **zero arguments**, exactly matching the installed
`/etc/sudoers.d/90-pfsense-ha-lab` rule. Without it, sudoers would
allow that path *with any arguments*; the script's own refusal of
every argument (exit 2) is defence-in-depth on top of the sudoers
restriction, not a substitute for it.

Security tradeoff, stated plainly:

- There is **no `NOPASSWD:ALL`** and no arbitrary-command passwordless
  sudo. Only that one reviewed script path, with no arguments, may
  run passwordlessly, and
  the script itself **refuses every argument** (exit 2) and requires
  EUID 0, so the passwordless route cannot be steered into other
  behaviour. No graphical privilege-escalation helper is used anywhere.
- The tradeoff is real: anyone able to act as user `nkz` on this host
  can run that script as root without a password prompt. The mitigation
  is procedural — the script is reviewed like code (via PRs) before it
  may change, is idempotent, and only installs the listed packages,
  applies the listed NetworkManager profiles and sysctl settings, then
  verifies. If the checkout ever becomes writable by untrusted users,
  this sudoers entry must be removed/re-scoped.

What the bootstrap does, in order:

1. Installs any missing host packages non-interactively
   (`DEBIAN_FRONTEND=noninteractive`, debconf-preseeded via
   `debconf-set-selections` when present so `iptables-persistent`
   never prompts; `apt-get update` + install run only when something
   is missing. Packages include `qemu-system-x86`, `network-manager`,
   `iproute2`, `procps`, `util-linux` and `debconf`).
2. Runs `host-bridges.sh --apply` with `LAB_CONFIRM=YES` (creates or
   updates the five NetworkManager profiles when they are missing or
   inactive, then activates them; profiles already active are left
   untouched).
3. (Re)writes and applies the persistent IP-forwarding and
   bridge-netfilter sysctls, plus the `br_netfilter` modules-load entry.
4. Runs `LAB_CONFIRM=YES cloud-nat.sh --apply`: validates the NAT
   source with `nft -c -f`, installs `cloud-nat.nft`, `cloud-nat-load.sh`,
   `90-pfsense-ha-lab-nat` and `pfsense-ha-lab-nat.service` under `/etc`
   only when they changed, daemon-reloads only if the unit changed,
   enables the unit and reload-or-restarts it only when something changed
   or it is inactive (an unchanged active service is left alone,
   preserving live nft counters for the diagnostic snapshot; force a
   reload after editing the sources with
   `systemctl reload pfsense-ha-lab-nat.service`) (explicit SNAT of
   `10.10.10.0/24` to the current uplink IPv4, excluding intra-lab and
   multicast destinations, in iptables-nft nat POSTROUTING, the sole NAT
   path, plus forward accepts/counters in table `inet labnat` and the
   FORWARD accepts, persisted across reboots; the dispatcher reloads the
   unit when NetworkManager reports an uplink address or connectivity
   change). The distro `nftables.service` stays disabled; only our
   table `inet labnat` is loaded by nft, alongside our own iptables-nft
   nat/FORWARD rules. The nft file is transactional, so a reload replaces
   the table atomically and a bad file leaves the previous one in place.
5. Verifies the live state, snapshots firewall diagnostics (including
   the loaded `labnat` table and `iptables-save`, a conntrack sample
   when the `conntrack` tool is present, and a concurrent 3 s /
   20-packet `tcpdump` sample on `cloud-shim` and `wlp0s20f3`) and
   prints a summary. The packet sample never fails the bootstrap: a
   missing `tcpdump`/`timeout` or an empty capture is tolerated.
   Full output is logged to `/var/log/pfsense-ha-lab-bootstrap.log`.

Manual root-context run (not `sudo LAB_CONFIRM=YES …`, which does not
work because sudo resets the environment): `sudo -i`, then
`LAB_CONFIRM=YES infra/kvm/cloud-nat.sh --apply`. `root-bootstrap.sh`
above remains the preferred entrypoint and passes the variable itself.

It is safe to re-run, including while `fw1`/`fw2` run: profiles that are
already active are skipped (`[skip] … already active; leaving it
untouched`) instead of being modified and reactivated, so libvirt vnet
taps and macvlan shims stay attached. Inactive or missing profiles are
still created/updated and activated. If an active profile has wrong
settings, verification fails loudly rather than silently reconfiguring
the link under the VMs; resolve it by shutting the VMs down, deactivating
the affected profile, and reapplying (or fixing the profile deliberately).
If NetworkManager's active state cannot be read, the script aborts rather
than risk reactivating a profile that may be active.

Stopping the VMs is not enough to make a bridge profile inactive:
NetworkManager keeps bridges active even without carrier
(`device.ignore-carrier`), so the active-profile guard still skips them
and verification keeps failing. With `fw1`/`fw2` shut down, deactivate
the affected profile (or device) first, then re-run the bootstrap:

```bash
nmcli connection down lab-br-lan    # or: nmcli device disconnect br-lan
sudo infra/kvm/root-bootstrap.sh
```

A deliberate manual repair is the same two steps the script uses:
`nmcli connection modify <profile> …` then `nmcli connection up <profile>`.
Concurrent runs are refused via a non-blocking `flock` on
`/run/lock/pfsense-ha-lab.lock` (also taken by a standalone
`host-bridges.sh --apply`; bootstrap → host-bridges re-entry is
recognised via `PFSENSE_HA_LAB_LOCK_HELD=1` and does not re-lock).

## Dry run (changes nothing)

```bash
infra/kvm/host-bridges.sh            # or with an absolute path
```

Check mode prints `[check] …` planned commands, requires no root, and
mutates nothing. `host-bridges.sh --help` prints usage. Applying
`host-bridges.sh --apply` directly still requires root **and**
`LAB_CONFIRM=YES`; the passwordless route above is only for
`root-bootstrap.sh` with no arguments.

## Verification

```bash
# Profiles exist, autoconnect, and are active on the expected devices
nmcli connection show --active | grep lab-
nmcli -g connection.autoconnect connection show lab-br-lan   # yes
nmcli -f bridge.stp,bridge.multicast-snooping,ipv4.method,ipv6.method connection show lab-br-lan
nmcli -f macvlan.mode,macvlan.parent,ipv4.addresses connection show lab-lan-shim  # mode bridge; parsable value (-g): 2

# Devices and addresses
ip -br link
ip -br addr show dev lan-shim        # 10.10.20.2/24
ip -br addr show dev cloud-shim      # 10.10.10.1/24
ip -4 addr show dev br-sync          # no "inet" line, ever
cat /sys/class/net/br-lan/bridge/stp_state            # 0
cat /sys/class/net/br-lan/bridge/multicast_snooping   # 0
sysctl net.ipv4.ip_forward           # = 1
sysctl net.bridge.bridge-nf-call-iptables net.bridge.bridge-nf-call-ip6tables \
       net.bridge.bridge-nf-call-arptables           # all = 0
cat /etc/modules-load.d/pfsense-ha-lab.conf         # br_netfilter
grep . /etc/sysctl.d/99-pfsense-ha-lab.conf

# Host NAT (M2 #13, #108): iptables-nft owns NAT; our nft table is
# forward accepts/counters only (diagnosis, no behaviour change).
sudo iptables -t nat -S POSTROUTING | grep 10.10.10.0/24  # RETURN lab/multicast + SNAT --to-source <uplink IPv4>
ip -4 route get 1.1.1.1 | grep -o 'src [0-9.]*'            # uplink IPv4 the SNAT uses
ls -l /etc/NetworkManager/dispatcher.d/90-pfsense-ha-lab-nat  # reloads NAT on uplink changes
sudo nft list table inet labnat   # forward accept counters, no postrouting/NAT
systemctl status pfsense-ha-lab-nat.service
systemctl is-enabled pfsense-ha-lab-nat.service   # enabled
sudo iptables -S FORWARD | grep 10.10.10.0/24  # ACCEPT rules (outbound + return)
# If Docker/UFW later rewrites FORWARD rules, re-ensure the accepts:
sudo systemctl reload pfsense-ha-lab-nat.service

# Readiness caveat: these checks prove the rules are loaded, not
# end-to-end guest connectivity. Verify from both guests (ping, DNS,
# TCP; see M2 #13 evidence).

# Optional: VM NICs land on the right bridges once domains are defined/started
virsh -c qemu:///system domiflist fw1
```

> Observation (2026-12-15, M1 golden run): with all VMs shut off the
> bridges have no carrier (`NO-CARRIER`/`DOWN`) and the macvlan shims
> may report `unavailable`/`LOWERLAYERDOWN` with no `inet` address,
> even though their profiles still define the static addresses above.
> Starting a VM returns carrier to `br-lan`/`br-cloud` and
> NetworkManager automatically reconnects both shims with
> `10.10.20.2/24` and `10.10.10.1/24` (verified on 2026-12-15).
> Therefore check the *profile* addresses with `nmcli` when the VMs
> are off, and the *device* addresses with `ip -br addr` while a VM
> is running.

`host-bridges.sh --apply` (and therefore the bootstrap) already runs
these checks and exits non-zero on any mismatch. In `--apply` mode it
polls up to ~15 s for NetworkManager to settle and asserts the
*persistent profile* properties (`bridge.stp`/`bridge.multicast-snooping`
= no, macvlan parent/mode/`tap=no`, IPv4 methods/addresses,
autoconnect = yes) as well as live state; for `macvlan.mode`,
`nmcli -g macvlan.mode` prints the parsable enum `2` for bridge on
NetworkManager 1.46 (this host), so the check accepts `2` or
`bridge` and rejects any other mode — a profile therefore cannot
pass on live state alone while being wrong after a reboot. Check
(dry-run) mode remains non-mutating and does not run this
verification.

## Reboot persistence expectation

After a reboot, NetworkManager autoconnects the five `lab-*` profiles
(stored under `/etc/NetworkManager/system-connections/`), recreating
`br-lan`/`br-sync`/`br-cloud` and the two macvlan shims with their
addresses (subject to the carrier note above),
`/etc/modules-load.d/pfsense-ha-lab.conf` loads `br_netfilter` before
systemd applies `/etc/sysctl.d/99-pfsense-ha-lab.conf` (forwarding on,
bridge-netfilter calls off), and `pfsense-ha-lab-nat.service` reloads
table `inet labnat` and re-ensures the iptables-nft nat/FORWARD rules
(also re-asserting the bridge-netfilter calls off). Re-run the
verification commands above after every reboot before starting the
domains. Persistence of
the *network* does not autostart the libvirt domains themselves; start
them explicitly as usual.

Status: this is still an expectation — since the NetworkManager
profiles were applied in M1, no live reboot-persistence test has
been run yet. Treat this section as expected behaviour and confirm
it with the verification commands after the first real reboot.

## Teardown / reset (manual root commands, not scripted)

Stop the VMs first, then remove the NAT unit and the profiles in
shim→bridge order:

```bash
virsh -c qemu:///system shutdown fw1   # and fw2; or destroy if stuck
sudo systemctl disable --now pfsense-ha-lab-nat.service   # ExecStop: --cleanup (rules + table)
sudo rm /etc/systemd/system/pfsense-ha-lab-nat.service \
  /etc/pfsense-ha-lab/cloud-nat.nft /etc/pfsense-ha-lab/cloud-nat-load.sh \
  /etc/NetworkManager/dispatcher.d/90-pfsense-ha-lab-nat
sudo systemctl daemon-reload
sudo nft delete table inet labnat      # --cleanup did it; ignore if absent
sudo nmcli connection delete lab-lan-shim lab-cloud-shim \
  lab-br-lan lab-br-sync lab-br-cloud
sudo rm /etc/sysctl.d/99-pfsense-ha-lab.conf \
  /etc/modules-load.d/pfsense-ha-lab.conf
sudo sysctl -w net.ipv4.ip_forward=0   # only if restoring the default
```

To reset and re-apply cleanly, just re-run the one-time bootstrap
command above: it re-creates anything missing and updates the rest.
