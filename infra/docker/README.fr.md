# infra/docker — Conteneurs LAN/cloud (macvlan)

[English](README.en.md)

Les conteneurs apparaissent comme des machines physiques sur les segments du
lab via le pilote **macvlan** (une MAC unique par conteneur, parent = pont
hôte). Docker rootful sur l'hôte Linux est requis (macvlan non supporté en
mode rootless).

| Fichier | Rôle |
|---|---|
| `create-networks.sh` | **Vérification seule par défaut** : affiche les deux commandes `docker network create` (réseaux externes macvlan `lab-lan` sur `br-lan`, `lab-cloud` sur `br-cloud`, avec `--aux-addresses` réservant les IP pare-feux/VIP/shim). `--apply` exige `LAB_CONFIRM=YES` |
| `compose.yaml` | Services à IP fixes et limites de ressources. Profils : `attack` (outils Kali), `elastic` (optionnel, lourd — seulement à la demande, `elasticsearch` .14). `syslog` n'a pas de profil et fait partie du jeu `core` par défaut |

Profil par défaut (`core`, sans sélecteur de profil) : `web` (nginx, .10),
`dns` (dnsmasq, .11), `syslog` (.12), `client` (client de test Alpine, .100),
`cloud-tester` (Alpine sur le réseau cloud, .100). Les tags d'images ne sont
**pas encore épinglés par digest** — les digests doivent être épinglés en
Phase 4 au premier pull, avant le début des expériences, et consignés dans
le journal de bord (le squelette ne télécharge rien).
