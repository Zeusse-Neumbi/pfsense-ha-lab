# 02 — Plan d'adressage

## Réseaux

| Réseau | Sous-réseau | Pont hôte | Passerelle | DHCP |
|---|---|---|---|---|
| CLOUD (côté WAN) | `10.10.10.0/24` | `br-cloud` | `10.10.10.1` (cloud-shim, NAT hôte) | désactivé |
| LAN | `10.10.20.0/24` | `br-lan` | `10.10.20.254` (VIP CARP) | pfSense Kea HA, plage `10.10.20.150-199` |
| SYNC | `172.16.20.0/30` | `br-sync` | aucune | désactivé |

Adresses des shim hôte (sous-interfaces macvlan sur l'hôte) : côté LAN
`10.10.20.2/24` (`lan-shim`, gestion), côté cloud `10.10.10.1/24`
(`cloud-shim`, passerelle WAN/NAT). `br-sync` n'a **aucune interface hôte**.

## Nœuds

| Équipement | WAN | LAN | SYNC | Ordre d'interfaces |
|---|---|---|---|---|
| FW1 (primaire) | `10.10.10.11/24` | `10.10.20.252/24` | `172.16.20.1/30` | wan, lan, opt1=SYNC |
| FW2 (secondaire) | `10.10.10.12/24` | `10.10.20.253/24` | `172.16.20.2/30` | wan, lan, opt1=SYNC |
| **VIP CARP LAN** | — | `10.10.20.254/24` VHID 1 | — | passerelle + DNS pour tous les clients LAN |
| **VIP CARP WAN** | `10.10.10.254/24` VHID 2 | — | — | adresse de traduction du NAT sortant |

Annonces CARP : base 1 s ; skew 1 sur FW1 (XMLRPC dérive ≈101 sur FW2).
Filter Host IDs : FW1=`1`, FW2=`2` (doivent différer). Les IP peer pfsync
sont croisées (FW1→`.2`, FW2→`.1`) ; la cible de synchronisation XMLRPC
n'existe **que sur FW1**.

## Conteneurs LAN (IP fixes, macvlan sur `br-lan`)

| Conteneur | IP | Rôle |
|---|---|---|
| web | `10.10.20.10` | serveur HTTP nginx (serveur web de la topologie de base) |
| dns | `10.10.20.11` | dnsmasq (DNS de la topologie de base ; écart AD — voir matrice) |
| syslog *(core/par défaut)* | `10.10.20.12` | collecteur central de journaux (monitoring léger ; service core/par défaut, sans profil) |
| linuxsrv *(VM optionnelle, éteinte par défaut)* | `10.10.20.13` | endpoint Linux dédié si une VM endpoint est nécessaire |
| elasticsearch *(profil `elastic`, optionnel/lourd, éteint par défaut)* | `10.10.20.14` | Elasticsearch optionnel et lourd, seulement à la demande |
| client | `10.10.20.100` | client de test Alpine (ping/curl/ssh/iperf3) |
| kali *(profil `attack`)* | `10.10.20.101` | conteneur d'outils CLI Kali |
| cloud-tester *(sur `br-cloud`)* | `10.10.10.100` | testeur côté WAN pour VIP/port-forward |

Services core/par défaut (sans profil) : `web`, `dns`, `syslog`, `client`,
et (sur `br-cloud`) `cloud-tester`. `kali` relève du profil `attack` ;
`elasticsearch` relève du profil `elastic` (lourd, éteint par défaut).

Réservées / jamais allouées par le DHCP ni l'IPAM Docker : `.1` (passerelle
cloud), `.2` (lan-shim), `.10`–`.13`, `.14` (elastic), `.100`–`.101`, `.252`, `.253`, `.254`.
