# 02 — Address plan

## Networks

| Network | Subnet | Host bridge | Gateway | DHCP |
|---|---|---|---|---|
| CLOUD (WAN side) | `10.10.10.0/24` | `br-cloud` | `10.10.10.1` (cloud-shim, host NAT) | off |
| LAN | `10.10.20.0/24` | `br-lan` | `10.10.20.254` (CARP VIP) | pfSense Kea HA, pool `10.10.20.150-199` |
| SYNC | `172.16.20.0/30` | `br-sync` | none | off |

Host shim addresses (macvlan sub-interfaces on the host): LAN side
`10.10.20.2/24` (`lan-shim`, management), cloud side `10.10.10.1/24`
(`cloud-shim`, WAN gateway/NAT). `br-sync` has **no host interface at all**.

## Nodes

| Device | WAN | LAN | SYNC | Interface order |
|---|---|---|---|---|
| FW1 (primary) | `10.10.10.11/24` | `10.10.20.252/24` | `172.16.20.1/30` | wan, lan, opt1=SYNC |
| FW2 (secondary) | `10.10.10.12/24` | `10.10.20.253/24` | `172.16.20.2/30` | wan, lan, opt1=SYNC |
| **LAN CARP VIP** | — | `10.10.20.254/24` VHID 1 | — | gateway + DNS for all LAN clients |
| **WAN CARP VIP** | `10.10.10.254/24` VHID 2 | — | — | outbound NAT translation address |

CARP advertising: base 1 s; skew 1 on FW1 (XMLRPC auto-derives ≈101 on FW2).
Filter Host IDs: FW1=`1`, FW2=`2` (must differ). pfsync peer IPs are crossed
(FW1→`.2`, FW2→`.1`); XMLRPC sync target exists **only on FW1**.

## LAN containers (fixed IPs, macvlan on `br-lan`)

| Container | IP | Role |
|---|---|---|
| web | `10.10.20.10` | nginx HTTP server (base-topology web server) |
| dns | `10.10.20.11` | dnsmasq (base-topology DNS; AD deviation — see matrix) |
| syslog *(core/default)* | `10.10.20.12` | central log collector (monitoring-lite; core/default service, no profile) |
| linuxsrv *(optional VM, off by default)* | `10.10.20.13` | dedicated Linux endpoint if a VM endpoint is needed |
| elasticsearch *(profile `elastic`, optional/heavy, off by default)* | `10.10.20.14` | optional heavy Elasticsearch, only on demand |
| client | `10.10.20.100` | Alpine test client (ping/curl/ssh/iperf3) |
| kali *(profile `attack`)* | `10.10.20.101` | Kali CLI tools container |
| cloud-tester *(on `br-cloud`)* | `10.10.10.100` | WAN-side tester for VIP/port-forward tests |

Core/default services (no profile): `web`, `dns`, `syslog`, `client`, and
(on `br-cloud`) `cloud-tester`. `kali` is profile `attack`;
`elasticsearch` is profile `elastic` (heavy, off by default).

Reserved / never allocated by DHCP or Docker IPAM: `.1` (cloud gateway),
`.2` (lan-shim), `.10`–`.13`, `.14` (elastic), `.100`–`.101`, `.252`, `.253`, `.254`.
