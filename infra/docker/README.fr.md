# infra/docker — Conteneurs LAN/cloud (macvlan)

[English](README.en.md)

Les conteneurs apparaissent comme des machines physiques sur les segments du
lab via le pilote **macvlan** (une MAC unique par conteneur, parent = pont
hôte). Docker rootful sur l'hôte Linux est requis (macvlan non supporté en
mode rootless).

## État déployé (2026-12-16)

| Conteneur | Service | Segment / IP | État |
|---|---|---|---|
| `lab-web` | `web` | lab-lan `10.10.20.10` | en marche |
| `lab-dns` | `dns` | lab-lan `10.10.20.11` | en marche |
| `lab-syslog` | `syslog` | lab-lan `10.10.20.12` | en marche |
| `lab-client` | `client` | lab-lan `10.10.20.100` | en marche |
| `lab-kali` | `kali` (profil `attack`) | lab-lan `10.10.20.101` | en marche |
| `lab-cloud-tester` | `cloud-tester` | lab-cloud `10.10.10.100` | en marche |

`lab-kali` relève du profil optionnel `attack` et a été démarré avec
`--profile attack` ; `elasticsearch` (profil `elastic`) n'est pas démarré.
Vérifications L2 de base réussies : `client` → `web` en HTTP et ICMP, dnsmasq
à l'écoute sur UDP/TCP 53, et syslog recevant une sonde UDP depuis `client`.
La matrice de connectivité complète est vérifiée par
`check-connectivity.sh` (IP des conteneurs, hôte/LAN, chemins
conteneur/web et services, cloud-tester vers la VIP WAN et sortie
Internet). Vérifié le 2026-12-17 : **26 réussis, 0 échec**.

| Volet de matrice | Contrôles vérifiés (2026-12-17) |
|---|---|
| hôte ↔ LAN | ping hôte vers `.10/.11/.12/.100/.101` et VIP LAN `.254` ; HTTP hôte `10.10.20.10` = 200 ; `lab-client` → `lan-shim` `10.10.20.2` ping |
| conteneurs ↔ web | `lab-client` curl 200 ; `lab-dns` wget ; `lab-kali` et `lab-syslog` bash `/dev/tcp` HTTP 200 |
| conteneurs ↔ services | `lab-client` → `lab-dns` TCP 53, `lab-syslog` TCP 514, ping VIP LAN `.254` |
| cloud-tester ↔ VIP | `lab-cloud-tester` → ping VIP WAN `10.10.10.254` (règle synchronisée `wan-vip-icmp.yml`) et ping cloud-shim `10.10.10.1` |
| client ↔ Internet | `lab-client` → ping `8.8.8.8`, TCP `1.1.1.1:443`, HTTPS `example.com` |

Vérifié sur la paire CE 2.9.2 `services-ready` (2026-12-17, M3 #16/PR #126) :
bail DHCP `10.10.20.151` (pool `.150–.199`) obtenu via la VIP LAN
`10.10.20.254` depuis `10.10.20.252` ; `web.lab.local` résout vers
`10.10.20.10` via la VIP LAN et via `lab-dns` ; l'état HTTPS client est
traduit vers la VIP CARP WAN `10.10.10.254` (règle NAT sortant hybride) ;
Kea DHCPv4 HA est actif sur les deux nœuds avec la session HA TCP 8765 sur
SYNC.

## Images épinglées

| Service | Référence d'image |
|---|---|
| `web` | `nginx:alpine@sha256:25a0ee122bb000ec1286aa01f6dd34c8e01fb1a2c730e723398c513093cdc2c8` |
| `dns` | `andyshinn/dnsmasq:latest@sha256:4fea93e30551a5971e8934c4b47f70d293c2774a9c7dae1edb1a663e2b2402a3` |
| `syslog` | `rsyslog/rsyslog:latest@sha256:cac80b5513d78de76c301151e4d248547bcf2b5161d9c891a4b10c302f76dd56` |
| `kali` | `kalilinux/kali-rolling:latest@sha256:a79b63a1439fb97f56f1029996d85769660f739127ea1137e7f633b95aed9b93` |
| base `client` | `alpine:3.20@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc` |
| `elasticsearch` | `docker.elastic.co/elasticsearch/elasticsearch:8.15.0@sha256:84a73ced8390c059e7bc2858595c68dc36e6f8bdb98895dcab0074eda35ac96e` |

Toutes les images cœur ont été tirées et épinglées par digest le 2026-12-16.
`elasticsearch` est épinglé sur le digest d'index du registre mais n'a **pas**
été tiré (profil optionnel lourd, ~2 Go).

L'image locale du client de test est construite depuis `client/Dockerfile`
(base Alpine épinglée + `bind-tools curl iproute2 iputils iperf3
openssh-client tcpdump`) et étiquetée `pfsense-ha-lab-client:local` ; elle est
utilisée par `client` et `cloud-tester`. Elle n'a pas de digest de registre :
reconstruire avec `docker build -t pfsense-ha-lab-client:local client`.
L'identifiant de l'image construite le 2026-12-16 était
`sha256:0ba88563724ead038923c0281d7606e9079b89e4bf41f58e3a0b34c2aadcec06`.

## Utilisation

```bash
# 1. Réseaux macvlan externes (une fois ; vérification seule par défaut, idempotent)
LAB_CONFIRM=YES ./create-networks.sh --apply

# 2. Déployer l'ensemble par défaut + les outils Kali (kali = profil "attack")
docker compose --profile attack up -d --build

# 3. État, IP et journaux
docker compose --profile attack ps -a
docker inspect --format '{{.Name}} {{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' \
  lab-web lab-dns lab-syslog lab-client lab-kali lab-cloud-tester
docker logs lab-dns

# 4. Matrice de connectivité en lecture seule (PASS/FAIL, sans sudo ni redémarrage)
./check-connectivity.sh
```

Elasticsearch optionnel (`10.10.20.14`, ~2 Go) : `docker compose --profile elastic up -d elasticsearch`.

## Fichiers

| Fichier | Rôle |
|---|---|
| `create-networks.sh` | Vérification seule par défaut ; `--apply` (avec `LAB_CONFIRM=YES`) crée les réseaux macvlan externes `lab-lan` (`br-lan`) et `lab-cloud` (`br-cloud`). Les réseaux existants sont ignorés. `--aux-address` ne réserve que les hôtes non-conteneurs (shims, interfaces pfSense, VIP WAN) ; les IP des conteneurs sont fixées dans `compose.yaml` et ne doivent pas y être réservées. |
| `compose.yaml` | Services à IP fixes, limites de ressources et digests épinglés. Profils : `attack` (outils Kali), `elastic` (optionnel, lourd). |
| `check-connectivity.sh` | Matrice de connectivité en vérification seule (`--help` est le seul argument) : conteneurs cœur à leurs IP prévues, hôte↔LAN (ping, HTTP 200 du web, client→lan-shim), conteneurs↔web, conteneurs↔services, cloud-tester↔VIP WAN/cloud-shim, client↔Internet. Affiche `PASS`/`FAIL` par contrôle et sort en erreur si un contrôle échoue. |
| `client/Dockerfile` | Image d'outils du client de test (aussi utilisée par `cloud-tester`). |
| `syslog/rsyslog.conf` | Collecteur rsyslog minimal : UDP/TCP 514, journaux vers stdout (`docker logs`). |
| `web-root/` | Site statique servi par `web`. |

## Remarques

- macvlan isole les conteneurs de l'adresse propre de l'hôte sur le pont
  parent : l'hôte les joint via les interfaces macvlan `lan-shim`/`cloud-shim`
  (`10.10.20.2` / `10.10.10.1`), et les conteneurs d'un segment joignent ces
  shims comme des pairs. Le trafic inter-segments (LAN ↔ cloud) est routé par
  pfSense, pas commuté par le pont.
- `dns` utilise l'image `andyshinn/dnsmasq`, ancienne mais épinglée. Son
  point d'entrée lance déjà `dnsmasq -k`, donc la commande compose ajoute
  seulement `--no-resolv --server=10.10.20.254 --log-queries` (le résolveur
  pfSense via la VIP CARP est le seul amont).
- `syslog` écoute sur 514 mais n'a pas de volume persistant : les journaux
  restent dans la sortie standard du conteneur pour l'instant.
- `kali` est l'image de base Kali rolling (outils installés à la demande) et
  reste dans le profil `attack`, en cohérence avec le plan d'adressage.
