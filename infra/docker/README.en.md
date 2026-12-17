# infra/docker — LAN/cloud containers (macvlan)

[Français](README.fr.md)

Containers appear as physical hosts on the lab segments via the **macvlan**
driver (unique MAC per container, parent = host bridge). Rootful Docker on
the Linux host is required (macvlan is unsupported rootless).

## Deployed state (2026-12-16)

| Container | Service | Segment / IP | State |
|---|---|---|---|
| `lab-web` | `web` | lab-lan `10.10.20.10` | running |
| `lab-dns` | `dns` | lab-lan `10.10.20.11` | running |
| `lab-syslog` | `syslog` | lab-lan `10.10.20.12` | running |
| `lab-client` | `client` | lab-lan `10.10.20.100` | running |
| `lab-kali` | `kali` (profile `attack`) | lab-lan `10.10.20.101` | running |
| `lab-cloud-tester` | `cloud-tester` | lab-cloud `10.10.10.100` | running |

`lab-kali` belongs to the optional `attack` profile and was started with
`--profile attack`; `elasticsearch` (`elastic` profile) is not started.
Basic L2 checks passed: `client` → `web` HTTP and ICMP, dnsmasq listening on
UDP/TCP 53, and syslog receiving a UDP probe from `client`. The full
connectivity matrix is checked by `check-connectivity.sh` (container IPs,
host/LAN, container/web and service paths, cloud-tester to WAN VIP and
Internet egress). Verified on 2026-12-17: **26 passed, 0 failed**.

| Matrix leg | Verified checks (2026-12-17) |
|---|---|
| host ↔ LAN | host ping to `.10/.11/.12/.100/.101` and LAN VIP `.254`; host HTTP `10.10.20.10` = 200; `lab-client` → `lan-shim` `10.10.20.2` ping |
| containers ↔ web | `lab-client` curl 200; `lab-dns` wget; `lab-kali` and `lab-syslog` bash `/dev/tcp` HTTP 200 |
| containers ↔ services | `lab-client` → `lab-dns` TCP 53, `lab-syslog` TCP 514, LAN VIP `.254` ping |
| cloud-tester ↔ VIP | `lab-cloud-tester` → WAN VIP `10.10.10.254` ping (via synced `wan-vip-icmp.yml` rule) and cloud-shim `10.10.10.1` ping |
| client ↔ Internet | `lab-client` → `8.8.8.8` ping, `1.1.1.1:443` TCP, HTTPS `example.com` |

Verified on the CE 2.9.2 `services-ready` pair (2026-12-17, M3 #16/PR #126):
DHCP lease `10.10.20.151` (pool `.150–.199`) obtained through the LAN VIP
`10.10.20.254` from `10.10.20.252`; `web.lab.local` resolves to `10.10.20.10`
via the LAN VIP and via `lab-dns`; client HTTPS state is translated to the
WAN CARP VIP `10.10.10.254` (hybrid outbound NAT rule); Kea DHCPv4 HA is
active on both nodes with the TCP 8765 HA session over SYNC.

## Pinned images

| Service | Image reference |
|---|---|
| `web` | `nginx:alpine@sha256:25a0ee122bb000ec1286aa01f6dd34c8e01fb1a2c730e723398c513093cdc2c8` |
| `dns` | `andyshinn/dnsmasq:latest@sha256:4fea93e30551a5971e8934c4b47f70d293c2774a9c7dae1edb1a663e2b2402a3` |
| `syslog` | `rsyslog/rsyslog:latest@sha256:cac80b5513d78de76c301151e4d248547bcf2b5161d9c891a4b10c302f76dd56` |
| `kali` | `kalilinux/kali-rolling:latest@sha256:a79b63a1439fb97f56f1029996d85769660f739127ea1137e7f633b95aed9b93` |
| `client` base | `alpine:3.20@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc` |
| `elasticsearch` | `docker.elastic.co/elasticsearch/elasticsearch:8.15.0@sha256:84a73ced8390c059e7bc2858595c68dc36e6f8bdb98895dcab0074eda35ac96e` |

All core images were pulled and pinned by digest on 2026-12-16.
`elasticsearch` is pinned to the registry index digest but was **not**
pulled (optional heavy profile, ~2 GB).

The local test-client image is built from `client/Dockerfile` (pinned Alpine
base + `bind-tools curl iproute2 iputils iperf3 openssh-client tcpdump`) and
tagged `pfsense-ha-lab-client:local`; it is used by `client` and
`cloud-tester`. It has no registry digest: rebuild with
`docker build -t pfsense-ha-lab-client:local client`. The built image ID on
2026-12-16 was `sha256:0ba88563724ead038923c0281d7606e9079b89e4bf41f58e3a0b34c2aadcec06`.

## Usage

```bash
# 1. External macvlan networks (once; check-only by default, idempotent)
LAB_CONFIRM=YES ./create-networks.sh --apply

# 2. Deploy the default set + Kali tools (kali is profile "attack")
docker compose --profile attack up -d --build

# 3. Status, IPs and logs
docker compose --profile attack ps -a
docker inspect --format '{{.Name}} {{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' \
  lab-web lab-dns lab-syslog lab-client lab-kali lab-cloud-tester
docker logs lab-dns

# 4. Read-only connectivity matrix (PASS/FAIL, no sudo, no restarts)
./check-connectivity.sh
```

Optional Elasticsearch (`10.10.20.14`, ~2 GB): `docker compose --profile elastic up -d elasticsearch`.

## Files

| File | Purpose |
|---|---|
| `create-networks.sh` | Check-only by default; `--apply` (with `LAB_CONFIRM=YES`) creates the external macvlan networks `lab-lan` (`br-lan`) and `lab-cloud` (`br-cloud`). Existing networks are skipped. `--aux-address` reserves only non-container hosts (shims, pfSense interfaces, WAN VIP); container IPs are fixed in `compose.yaml` and must not be reserved there. |
| `compose.yaml` | Services with fixed IPs, resource caps and pinned digests. Profiles: `attack` (Kali tools), `elastic` (optional, heavy). |
| `check-connectivity.sh` | Check-only connectivity matrix (`--help` is the only argument): core containers at their planned IPs, host↔LAN (ping, web HTTP 200, client→lan-shim), containers↔web, containers↔services, cloud-tester↔WAN VIP/cloud-shim, client↔Internet. Prints `PASS`/`FAIL` per check and exits non-zero on any failure. |
| `client/Dockerfile` | Test-client tool image (also used by `cloud-tester`). |
| `syslog/rsyslog.conf` | Minimal rsyslog collector: UDP/TCP 514, logs to stdout (`docker logs`). |
| `web-root/` | Static site served by `web`. |

## Notes

- macvlan isolates containers from the host's own address on the parent
  bridge: the host reaches them through the `lan-shim`/`cloud-shim` macvlan
  interfaces (`10.10.20.2` / `10.10.10.1`), and containers on a segment reach
  those shims as siblings. Cross-segment traffic (LAN ↔ cloud) is routed by
  pfSense, not switched by the bridge.
- `dns` uses the legacy but pinned `andyshinn/dnsmasq` image. Its entrypoint
  already runs `dnsmasq -k`, so the compose command only adds
  `--no-resolv --server=10.10.20.254 --log-queries` (pfSense resolver via the
  CARP VIP is the only upstream).
- `syslog` listens on 514 but has no persistent volume: logs live in the
  container stdout for now.
- `kali` is the Kali rolling base image (tools are installed on demand) and
  stays in profile `attack`, consistent with the address plan.
