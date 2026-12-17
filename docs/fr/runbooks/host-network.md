# Runbook — Réseau hôte persistant (ponts et shims)

Comment le réseau côté hôte du labo (`br-lan`, `br-sync`, `br-cloud`,
`lan-shim`, `cloud-shim`) est devenu persistant au redémarrage en M1
(issues #9 et #12), comment l’appliquer une fois, le vérifier, et le
démonter.

## Architecture

L’hôte tourne sous Ubuntu 24.04 avec NetworkManager actif
(systemd-networkd inactif) : les profils de connexion NetworkManager
sont donc le mécanisme de persistance. `host-bridges.sh` les crée/met à
jour avec `autoconnect yes` ; NetworkManager recrée les périphériques
au démarrage.

| Profil NM | Périphérique | Type | Paramètres |
|---|---|---|---|
| `lab-br-lan` | `br-lan` | bridge | STP désactivé, multicast snooping désactivé, `ipv4.method disabled`, `ipv6.method disabled` |
| `lab-br-sync` | `br-sync` | bridge | STP désactivé, multicast snooping désactivé, IPv4/IPv6 désactivés — **jamais d’adresse/interface hôte** |
| `lab-br-cloud` | `br-cloud` | bridge | STP désactivé, multicast snooping désactivé, `ipv4.method disabled`, `ipv6.method disabled` |
| `lab-lan-shim` | `lan-shim` | macvlan sur `br-lan`, mode `bridge`, `tap no` | statique `10.10.20.2/24` |
| `lab-cloud-shim` | `cloud-shim` | macvlan sur `br-cloud`, mode `bridge`, `tap no` | statique `10.10.10.1/24` |

- Le STP désactivé évite les délais de blocage de port au démarrage
  des VM.
- Le multicast snooping **désactivé** est obligatoire sur le pont LAN
  (et appliqué à tous les ponts du labo) : sans querier/port routeur,
  le snooping peut filtrer le multicast CARP `224.0.0.18` et casser la
  HA.
- Les NIC pfSense s’attachent aux ponts en type libvirt `bridge`
  (WAN→`br-cloud`, LAN→`br-lan`, SYNC→`br-sync` ; voir les modèles de
  domaine).
- Le même fichier sysctl persiste `net.ipv4.ip_forward=1` **et** désactive
  les appels bridge-netfilter
  (`net.bridge.bridge-nf-call-{iptables,ip6tables,arptables}=0`), et
  `/etc/modules-load.d/pfsense-ha-lab.conf` charge `br_netfilter` au
  démarrage (systemd-modules-load s’exécute avant systemd-sysctl, donc les
  sysctls du pont existent pour être réglés). Les appels bridge-netfilter
  sont désactivés car br_netfilter fait traverser netfilter deux fois à une
  trame pont→macvlan cloud-shim — une passe pontée, puis la vraie passe
  routée : conntrack/NAT se lie à la passe pontée et le paquet routé sort
  de l’uplink sans SNAT (#108).
- Ce runbook couvre la persistance des liens/adresses. Le NAT hôte du
  segment cloud est appliqué séparément par `pfsense-ha-lab-nat.service`
  (`cloud-nat.nft` + `cloud-nat-load.sh`), que `root-bootstrap.sh` installe
  et active via `LAB_CONFIRM=YES cloud-nat.sh --apply`. Les règles sont
  limitées au sous-réseau source du labo `10.10.10.0/24` et à une
  destination hors labo, jamais à l’interface d’entrée/sortie. Les
  destinations intra-labo (`10.10.10.0/24`) et le multicast
  (`224.0.0.0/4`) sont exclus du NAT par iptables-nft nat POSTROUTING,
  unique chemin NAT : gardes RETURN, puis SNAT explicite `--to-source` de
  l’IPv4 de l’uplink de la route par défaut (`ip -4 route get 1.1.1.1`)
  pour `10.10.10.0/24`. Le dispatcher NetworkManager
  `90-pfsense-ha-lab-nat` recharge l’unité sur `up`, `dhcp4-change` ou
  `connectivity-change` de l’uplink, donc un nouveau bail DHCP remplace
  l’ancienne source SNAT. Le chargeur ré-affirme `bridge-nf-call-*=0` à
  chaque chargement/rechargement, ce qui a été vérifié en direct comme
  rétablissant la sortie des VM (ping, TCP et DNS depuis FW1/FW2). La
  table nft ne fournit plus que les acceptations forward et les compteurs
  de diagnostic (`nft list table inet labnat`, #108). Il s’agit uniquement
  d’un sous-réseau RFC1918 contrôlé par le labo. L’unité garantit aussi, de
  façon idempotente, des règles iptables ACCEPT dans FORWARD (sortie vers
  des destinations hors labo, retour établi) fondées sur le même
  sous-réseau, donc le montage fonctionne même si la politique FORWARD est
  DROP ; aucune chaîne n’est vidée ni réécrite.

```
fw1/fw2 virtio NICs ── br-cloud ── cloud-shim 10.10.10.1 (NAT hôte)
                  └── br-lan   ── lan-shim   10.10.20.2 (mgmt hôte)
                  └── br-sync  ── (aucune interface hôte du tout)
```

## Application unique (la seule commande sudo sans mot de passe)

```bash
sudo "/home/nkz/Projects/Projet SSR/pfsense-ha-lab/infra/kvm/root-bootstrap.sh"
```

L’exécuter **sans aucun argument**. Ce chemin de script exact est la
seule entrée du drop-in sudoers restreint
`/etc/sudoers.d/90-pfsense-ha-lab` (installé une fois à la main en
root, relu via le processus de revue du dépôt) :

```
nkz ALL=(root) NOPASSWD: "/home/nkz/Projects/Projet SSR/pfsense-ha-lab/infra/kvm/root-bootstrap.sh" ""
```

Le `""` final est essentiel : dans sudoers, il restreint la commande
à **zéro argument**, exactement comme la règle installée dans
`/etc/sudoers.d/90-pfsense-ha-lab`. Sans lui, sudoers autoriserait
ce chemin *avec n’importe quels arguments* ; le refus par le script
de tout argument (exit 2) est une défense en profondeur en plus de
la restriction sudoers, pas un substitut.

Compromis de sécurité, dit clairement :

- Il n’y a **aucun `NOPASSWD:ALL`** ni de sudo sans mot de passe pour
  une commande arbitraire. Seul ce chemin de script relu, sans
  argument, peut s’exécuter sans mot de passe, et le script lui-même
  **refuse tout argument**
  (exit 2) et exige EUID 0 : la voie sans mot de passe ne peut donc pas
  être détournée vers un autre comportement. Aucun outil graphique
  d’élévation de privilèges n’est utilisé nulle part.
- Le compromis est réel : quiconque peut agir en tant qu’utilisateur
  `nkz` sur cet hôte peut exécuter ce script en root sans demande de
  mot de passe. La parade est procédurale — le script est relu comme du
  code (via PR) avant de pouvoir changer, il est idempotent, il
  n’installe que les paquets listés, n’applique que les profils
  NetworkManager et les réglages sysctl listés, puis vérifie. Si le
  checkout devenait un jour inscriptible par des utilisateurs non
  fiables, cette entrée sudoers devrait être supprimée/re-délimitée.

Ce que fait le bootstrap, dans l’ordre :

1. Installe les paquets hôte manquants de façon non interactive
   (`DEBIAN_FRONTEND=noninteractive`, debconf pré-amorcé via
   `debconf-set-selections` si présent pour que `iptables-persistent`
   ne demande jamais rien ; `apt-get update` + installation seulement
   si quelque chose manque. Paquets dont `qemu-system-x86`,
   `network-manager`, `iproute2`, `procps`, `util-linux` et `debconf`).
2. Exécute `host-bridges.sh --apply` avec `LAB_CONFIRM=YES` (crée ou met
   à jour les cinq profils NetworkManager s’ils manquent ou sont
   inactifs, puis les active ; les profils déjà actifs restent
   intacts).
3. (Ré)écrit et applique les sysctls persistants de forwarding IP et de
   désactivation du bridge-netfilter, plus l’entrée `br_netfilter` dans
   modules-load.d.
4. Exécute `LAB_CONFIRM=YES cloud-nat.sh --apply` : valide la source
   NAT avec `nft -c -f`, installe `cloud-nat.nft`, `cloud-nat-load.sh`,
   `90-pfsense-ha-lab-nat` et `pfsense-ha-lab-nat.service` sous `/etc`
   seulement s’ils ont changé, fait un daemon-reload seulement si l’unité
   a changé, active l’unité et la recharge-ou-redémarre seulement si
   quelque chose a changé ou si elle est inactive (un service actif
   inchangé est laissé tranquille, ce qui préserve les compteurs nft en
   direct pour l’instantané de diagnostic ; forcer un rechargement après
   édition des sources avec
   `systemctl reload pfsense-ha-lab-nat.service`) (SNAT explicite de
   `10.10.10.0/24` vers l’IPv4 courante de l’uplink, en excluant les
   destinations intra-labo et multicast, dans iptables-nft nat
   POSTROUTING, unique chemin NAT, plus les acceptations forward/compteurs
   de la table `inet labnat` et les ACCEPT FORWARD, persistants aux
   redémarrages ; le dispatcher recharge l’unité quand NetworkManager
   signale un changement d’adresse ou de connectivité de l’uplink). Le `nftables.service` de la
   distribution reste désactivé ; seule notre table `inet labnat` est
   chargée par nft, à côté de nos propres règles iptables-nft nat/FORWARD. Le
   fichier nft est transactionnel : un rechargement remplace
   la table de façon atomique et un fichier invalide laisse l’ancienne
   en place.
5. Vérifie l’état réel, capture le diagnostic firewall (dont la table
   `labnat` chargée et `iptables-save`, un échantillon conntrack si
   l’outil `conntrack` est présent, et un échantillon `tcpdump`
   concurrent de 3 s / 20 paquets sur `cloud-shim` et `wlp0s20f3`) et
   affiche un bilan. L’échantillon de paquets ne fait jamais échouer le
   bootstrap : l’absence de `tcpdump`/`timeout` ou une capture vide est
   tolérée.
   La sortie complète est journalisée dans
   `/var/log/pfsense-ha-lab-bootstrap.log`.

Exécution manuelle en contexte root (pas `sudo LAB_CONFIRM=YES …`, qui
ne marche pas car sudo réinitialise l’environnement) : `sudo -i`, puis
`LAB_CONFIRM=YES infra/kvm/cloud-nat.sh --apply`. Le `root-bootstrap.sh`
ci-dessus reste le point d’entrée préféré et transmet lui-même la
variable.

Le relancer est sans danger, y compris pendant que `fw1`/`fw2`
tournent : les profils déjà actifs sont ignorés (`[skip] … already
active; leaving it untouched`) au lieu d’être modifiés et réactivés, ce
qui garde attachés les taps vnet de libvirt et les shims macvlan. Les
profils inactifs ou absents sont toujours créés/mis à jour puis
activés. Si un profil actif a de mauvais réglages, la vérification
échoue explicitement au lieu de reconfigurer silencieusement le lien
sous les VM ; il faut alors arrêter les VM, désactiver le profil concerné
et réappliquer (ou corriger le profil sciemment). Si l’état actif de
NetworkManager ne peut pas être lu, le script s’arrête au lieu de
risquer de réactiver un profil qui pourrait être actif.

Arrêter les VM ne suffit pas à rendre un profil de pont inactif :
NetworkManager garde les ponts actifs même sans porteuse
(`device.ignore-carrier`), donc la garde des profils actifs les ignore
toujours et la vérification continue d’échouer. Une fois `fw1`/`fw2`
arrêtées, désactivez d’abord le profil (ou le périphérique) concerné,
puis relancez le bootstrap :

```bash
nmcli connection down lab-br-lan    # ou : nmcli device disconnect br-lan
sudo infra/kvm/root-bootstrap.sh
```

Une réparation manuelle délibérée reprend les deux étapes du script :
`nmcli connection modify <profil> …` puis `nmcli connection up <profil>`.
Les exécutions concurrentes sont refusées par un `flock` non bloquant
sur `/run/lock/pfsense-ha-lab.lock` (aussi pris par un
`host-bridges.sh --apply` autonome ; la réentrée bootstrap →
host-bridges est reconnue via `PFSENSE_HA_LAB_LOCK_HELD=1` et ne
re-verrouille pas).

## Simulation (ne change rien)

```bash
infra/kvm/host-bridges.sh            # ou avec un chemin absolu
```

Le mode vérification affiche les commandes planifiées `[check] …`,
n’exige pas root et ne modifie rien. `host-bridges.sh --help` affiche
l’usage. Appliquer `host-bridges.sh --apply` directement exige toujours
root **et** `LAB_CONFIRM=YES` ; la voie sans mot de passe ci-dessus est
réservée à `root-bootstrap.sh` sans argument.

## Vérification

```bash
# Les profils existent, sont en autoconnect et actifs sur les bons périphériques
nmcli connection show --active | grep lab-
nmcli -g connection.autoconnect connection show lab-br-lan   # yes
nmcli -f bridge.stp,bridge.multicast-snooping,ipv4.method,ipv6.method connection show lab-br-lan
nmcli -f macvlan.mode,macvlan.parent,ipv4.addresses connection show lab-lan-shim  # mode bridge ; valeur parsable (-g) : 2

# Périphériques et adresses
ip -br link
ip -br addr show dev lan-shim        # 10.10.20.2/24
ip -br addr show dev cloud-shim      # 10.10.10.1/24
ip -4 addr show dev br-sync          # aucune ligne "inet", jamais
cat /sys/class/net/br-lan/bridge/stp_state            # 0
cat /sys/class/net/br-lan/bridge/multicast_snooping   # 0
sysctl net.ipv4.ip_forward           # = 1
sysctl net.bridge.bridge-nf-call-iptables net.bridge.bridge-nf-call-ip6tables \
       net.bridge.bridge-nf-call-arptables           # tous = 0
cat /etc/modules-load.d/pfsense-ha-lab.conf         # br_netfilter
grep . /etc/sysctl.d/99-pfsense-ha-lab.conf

# NAT hôte (M2 #13, #108) : iptables-nft assure le NAT ; notre table nft
# ne porte que les acceptations forward et les compteurs (diagnostic,
# aucun changement de comportement).
sudo iptables -t nat -S POSTROUTING | grep 10.10.10.0/24  # RETURN labo/multicast + SNAT --to-source <IPv4 uplink>
ip -4 route get 1.1.1.1 | grep -o 'src [0-9.]*'            # IPv4 uplink utilisée par le SNAT
ls -l /etc/NetworkManager/dispatcher.d/90-pfsense-ha-lab-nat  # recharge le NAT sur changement d’uplink
sudo nft list table inet labnat   # compteurs forward, aucune chaîne postrouting/NAT
systemctl status pfsense-ha-lab-nat.service
systemctl is-enabled pfsense-ha-lab-nat.service   # enabled
sudo iptables -S FORWARD | grep 10.10.10.0/24  # règles ACCEPT (sortie + retour)
# Si Docker/UFW réécrit ensuite les règles FORWARD, les ré-assurer :
sudo systemctl reload pfsense-ha-lab-nat.service

# Réserve sur la preuve : ces contrôles prouvent que les règles sont
# chargées, pas la connectivité de bout en bout des invités. Vérifier
# depuis les deux invités (ping, DNS, TCP ; voir les preuves M2 #13).

# Optionnel : les NIC des VM tombent sur les bons ponts une fois les domaines définis/démarrés
virsh -c qemu:///system domiflist fw1
```

> Observation (2026-12-15, exécution dorée M1) : avec toutes les VM
> arrêtées, les ponts n’ont pas de porteuse (`NO-CARRIER`/`DOWN`) et les
> shims macvlan peuvent se déclarer `unavailable`/`LOWERLAYERDOWN` sans
> adresse `inet`, même si leurs profils définissent toujours les
> adresses statiques ci-dessus. Démarrer une VM rétablit la porteuse
> sur `br-lan`/`br-cloud` et NetworkManager reconnecte
> automatiquement les deux shims avec `10.10.20.2/24` et
> `10.10.10.1/24` (vérifié le 2026-12-15). Vérifiez donc les adresses
> des *profils* avec `nmcli` quand les VM sont arrêtées, et les
> adresses des *périphériques* avec `ip -br addr` quand une VM tourne.

`host-bridges.sh --apply` (et donc le bootstrap) exécute déjà ces
vérifications et sort en erreur au premier écart. En mode `--apply`,
il sonde jusqu’à ~15 s la stabilisation de NetworkManager et contrôle
les propriétés *persistantes des profils* (`bridge.stp`/
`bridge.multicast-snooping` = no, macvlan parent/mode/`tap=no`,
méthodes/adresses IPv4, autoconnect = yes) en plus de l’état réel ;
pour `macvlan.mode`, `nmcli -g macvlan.mode` affiche l’énumération
parsable `2` pour le mode bridge sur NetworkManager 1.46 (cet hôte),
donc le contrôle accepte `2` ou `bridge` et rejette tout autre mode
— un profil ne peut donc pas passer sur le seul état réel tout en
étant faux après redémarrage. Le mode vérification (simulation)
reste sans mutation et n’exécute pas cette vérification.

## Persistance au redémarrage

Après un redémarrage, NetworkManager reconnecte automatiquement les
cinq profils `lab-*` (stockés sous
`/etc/NetworkManager/system-connections/`), recréant
`br-lan`/`br-sync`/`br-cloud` et les deux shims macvlan avec leurs
adresses (sous réserve de la remarque sur la porteuse ci-dessus),
`/etc/modules-load.d/pfsense-ha-lab.conf` charge `br_netfilter` avant que
systemd n’applique `/etc/sysctl.d/99-pfsense-ha-lab.conf` (forwarding
actif, appels bridge-netfilter désactivés), et
`pfsense-ha-lab-nat.service` recharge la table `inet labnat` et ré-assure
les règles iptables-nft nat/FORWARD (en ré-affirmant aussi les appels
bridge-netfilter désactivés). Relancer les commandes de vérification
ci-dessus après chaque redémarrage, avant de démarrer les domaines. La
persistance du *réseau* ne démarre pas les domaines libvirt eux-mêmes ;
les démarrer explicitement comme d’habitude.

Statut : il s’agit encore d’une attente — depuis l’application des
profils NetworkManager en M1, aucun test réel de persistance au
redémarrage n’a encore été exécuté. Considérer cette section comme
le comportement attendu et le confirmer avec les commandes de
vérification après le premier redémarrage réel.

## Démontage / réinitialisation (commandes root manuelles, non scriptées)

Arrêter d’abord les VM, puis supprimer l’unité NAT et les profils dans
l’ordre shim→pont :

```bash
virsh -c qemu:///system shutdown fw1   # et fw2 ; ou destroy si bloqué
sudo systemctl disable --now pfsense-ha-lab-nat.service   # ExecStop : --cleanup (règles + table)
sudo rm /etc/systemd/system/pfsense-ha-lab-nat.service \
  /etc/pfsense-ha-lab/cloud-nat.nft /etc/pfsense-ha-lab/cloud-nat-load.sh \
  /etc/NetworkManager/dispatcher.d/90-pfsense-ha-lab-nat
sudo systemctl daemon-reload
sudo nft delete table inet labnat      # --cleanup l’a fait ; ignorer si absente
sudo nmcli connection delete lab-lan-shim lab-cloud-shim \
  lab-br-lan lab-br-sync lab-br-cloud
sudo rm /etc/sysctl.d/99-pfsense-ha-lab.conf \
  /etc/modules-load.d/pfsense-ha-lab.conf
sudo sysctl -w net.ipv4.ip_forward=0   # seulement pour revenir au défaut
```

Pour repartir proprement, relancer simplement la commande bootstrap
unique ci-dessus : elle recrée ce qui manque et met à jour le reste.
