# Runbook — Troubleshooting HA

| Symptom | Likely cause | Check / fix |
|---|---|---|
| Both nodes MASTER | CARP heartbeats not exchanged (L2) | Bridge type (not macvtap); VHID/password/mask match per VIP; `tcpdump -i br-lan proto 112`; check tap is UP and bridge FDB (`bridge fdb show br-lan`) |
| VIP stuck INIT | Interface has no link | `virsh -c qemu:///system domiflist fw1`; cable connected; correct bridge per NIC |
| Primary stuck BACKUP | Demotion stuck non-zero | `sysctl net.inet.carp.demotion` on FW1; fix down interface first |
| XMLRPC sync fails | Password/port/protocol mismatch; SYNC rule missing; interface order differs | System logs on FW1; HTTPS 443 both GUIs; compare `config.xml` interface sections |
| pfsync not syncing | Rule/interface/peer wrong | Allow proto pfsync on SYNC; crossed peer IPs; ping SYNC IPs; both Host IDs in status |
| Kea HA offline | 8765/8766 blocked; clock skew; cloned DUID | SYNC rules; NTP both nodes; fresh installs (no raw clone) |
| WAN gateway down | Cloud shim/NAT gateway not answering ICMP | Set gateway monitor IP `8.8.8.8` or disable monitoring for that gateway |
| No Internet after VIPs | Outbound NAT still on interface IP, or WAN private/bogon block ON | Hybrid NAT → WAN VIP; uncheck both blocks on WAN |
| Failover breaks sessions | pfsync off or NAT not on VIP | E04 ablation logic; check translation address in NAT rules |

> Note: for a non-root user, a bare `virsh` invocation defaults to
> `qemu:///session` and shows no system domains; the lab domains live on
> `qemu:///system`, so always pass `-c qemu:///system` (or set
> `LIBVIRT_DEFAULT_URI=qemu:///system`).
