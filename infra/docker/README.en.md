# infra/docker — LAN/cloud containers (macvlan)

[Français](README.fr.md)

Containers appear as physical hosts on the lab segments via the **macvlan**
driver (unique MAC per container, parent = host bridge). Rootful Docker on
the Linux host is required (macvlan is unsupported rootless).

| File | Purpose |
|---|---|
| `create-networks.sh` | **Check-only by default**: prints the two `docker network create` commands (external macvlan nets `lab-lan` on `br-lan`, `lab-cloud` on `br-cloud`, with `--aux-addresses` reserving firewall/VIP/shim IPs). `--apply` needs `LAB_CONFIRM=YES` |
| `compose.yaml` | Services with fixed IPs and resource caps. Profiles: `attack` (Kali tools), `monitoring` (syslog), `elastic` (optional, heavy — only on demand) |

Default profile (`core`): `web` (nginx, .10), `dns` (dnsmasq, .11), `client`
(Alpine test client, .100), `cloud-tester` (Alpine on cloud net, .100),
`syslog` (.12). Image names are **not pinned by digest yet** — pinning happens
in Phase 4 at first pull (the scaffold downloads nothing).
