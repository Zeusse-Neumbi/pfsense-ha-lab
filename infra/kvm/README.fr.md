# infra/kvm — Couche KVM/libvirt

[English](README.en.md)

| Fichier | Rôle |
|---|---|
| `domain-fw1.xml` / `domain-fw2.xml` | Modèles de domaine libvirt : machine `q35`, 1 vCPU, 2 Go de RAM, ISO unattended pfSense CE 2.7.2 sur CD-ROM SATA, disque virtio + 3 NIC virtio épinglés aux slots PCI hérités 7 (disque) et 4/5/6 (WAN/LAN/SYNC) du bus 0, démarrage `hd` puis `cdrom`, `<cpu mode='host-passthrough'>`, série + console (pty), graphiques VNC |
| `build-unattended-iso.sh` | Reconstruit une ISO pfSense CE 2.7.2 pour une installation sans surveillance : corrige `rc.local`/`auto`, remplace `scriptedpart` par celui de FreeBSD 14.1, et ajoute dans loader.conf la console série (`comconsole,vidconsole`) ainsi que les chargements de modules virtio/e1000 (`virtio_load`, `virtio_pci_load`, `virtio_blk_load`, `if_vtnet_load`, `if_em_load`). Exige `xorriso`, `growisofs`, `curl`, `xz` ; télécharge l’ISO boot-only FreeBSD 14.1 depuis le miroir d’archive sauf si `FREEBSD_ISO` est défini |
| `host-bridges.sh` | Réseau hôte persistant via NetworkManager. **Vérification seule par défaut** (affiche les commandes planifiées, ne change rien ; `--help` affiche l’usage). `--apply` exige root + `LAB_CONFIRM=YES`, se sérialise avec `flock` (`/run/lock/pfsense-ha-lab.lock`) ; crée/met à jour `lab-br-lan`/`lab-br-sync`/`lab-br-cloud` + `lab-lan-shim`/`lab-cloud-shim` (autoconnect, STP/multicast-snooping désactivés, `br-sync` sans adresse), persiste `ip_forward=1` et `bridge-nf-call-{iptables,ip6tables,arptables}=0` (plus `br_netfilter` dans modules-load.d, #108), puis sonde jusqu’à ~15 s et vérifie l’état réel ainsi que les propriétés persistantes des profils (`macvlan.mode` accepte la valeur parsable `2` ou `bridge`). Les profils déjà actifs sont ignorés, donc `--apply` est sans danger pendant que les VM tournent |
| `root-bootstrap.sh` | Unique point d’entrée root relu (aucun argument accepté) : installe les paquets hôte manquants (dont `qemu-system-x86`, `network-manager`, `iproute2`, `procps`, `util-linux`, `debconf` ; pré-amorçage via `debconf-set-selections` si présent), se sérialise avec `flock`, exécute `host-bridges.sh --apply`, persiste le forwarding et la désactivation du bridge-netfilter, installe/active le NAT hôte via `LAB_CONFIRM=YES cloud-nat.sh --apply`, vérifie et capture le diagnostic (nft/iptables/ufw, un échantillon conntrack si l’outil est présent, et un échantillon `tcpdump` concurrent de 3 s / 20 paquets sur `cloud-shim` et `wlp0s20f3`) ; journalise dans `/var/log/pfsense-ha-lab-bootstrap.log`. Seul chemin sudo sans mot de passe (sudoers restreint `/etc/sudoers.d/90-pfsense-ha-lab`, chemin exact du script seul, sans argument) — **exécuté avec succès en M1 (#12)** ; la réexécution est idempotente. Voir le runbook host-network |
| `cloud-nat.nft` | Table nftables `inet labnat` pour le segment cloud : acceptations forward et compteurs de diagnostic par règle uniquement, sans NAT (le NAT est assuré par iptables-nft, voir `cloud-nat-load.sh`) ; limitée au sous-réseau source et à la destination plutôt qu’à l’interface ; le sous-réseau est une plage RFC1918 contrôlée par le labo (#108). La cause racine de #108 était la double traversée br_netfilter (passe pontée puis routée), donc `cloud-nat-load.sh` ré-affirme les appels bridge-netfilter désactivés. Installée dans `/etc/pfsense-ha-lab/` et chargée de façon persistante par `pfsense-ha-lab-nat.service` (M2 #13). Compteurs visibles via `nft list table inet labnat` |
| `cloud-nat.sh` | Auxiliaire `--apply` (root **et** `LAB_CONFIRM=YES`, plus `--help`) : valide la source avec `nft -c -f`, installe `cloud-nat.nft`, `cloud-nat-load.sh`, `90-pfsense-ha-lab-nat` et `pfsense-ha-lab-nat.service` seulement s’ils diffèrent des copies installées, `daemon-reload` seulement si l’unité a changé, active l’unité et la recharge-ou-redémarre seulement si quelque chose a changé ou si elle est inactive (un service actif inchangé est ignoré pour préserver les compteurs nft en direct), puis affiche la table chargée et l’état du service ; prend un `flock` (`/run/lock/pfsense-ha-lab.lock`) sauf si `root-bootstrap.sh` le détient déjà ; relançable sans risque. À exécuter dans un contexte root (`sudo -i`, puis `LAB_CONFIRM=YES … --apply` ; `sudo LAB_CONFIRM=…` ne marche pas, sudo réinitialise l’environnement). Appelé par `root-bootstrap.sh` |
| `cloud-nat-load.sh` | Chargeur installé dans `/etc/pfsense-ha-lab/cloud-nat-load.sh` (0755) et exécuté par l’unité : ré-affirme `net.bridge.bridge-nf-call-{iptables,ip6tables,arptables}=0` (double passe br_netfilter, #108), valide (`nft -c -f`) et charge de façon transactionnelle `cloud-nat.nft` (en refusant une chaîne postrouting), puis garantit de façon idempotente (test `-C`, insertion `-I … 1`) les règles `iptables-nft nat POSTROUTING` (RETURN pour l’intra-labo `10.10.10.0/24` et le multicast `224.0.0.0/4`, puis SNAT explicite `--to-source` de l’IPv4 de l’uplink de la route par défaut via `ip -4 route get 1.1.1.1`, ou `LAB_UPLINK_IP` pour les tests ; un bail changé, une MASQUERADE héritée ou un doublon est remplacé ; inspection via `iptables -t nat -S POSTROUTING \| grep 10.10.10.0/24`), unique chemin NAT, et les règles FORWARD ACCEPT fondées sur `10.10.10.0/24` et la destination plutôt que sur l’interface (sortie `-s 10.10.10.0/24 ! -d 10.10.10.0/24`, retour `-d 10.10.10.0/24 -m conntrack --ctstate ESTABLISHED,RELATED`) sans vider les chaînes Docker/libvirt/UFW. La table `inet labnat` ne fournit que les acceptations forward et les compteurs ; `--cleanup` supprime exactement ces règles nat/FORWARD (toutes copies) et la table `inet labnat` |
| `pfsense-ha-lab-nat.service` | Oneshot systemd (`RemainAfterExit=yes`) : `ExecStart`/`ExecReload` exécutent `cloud-nat-load.sh` (bridge-netfilter ré-affirmé désactivé, chargement transactionnel de `inet labnat` + règles nat POSTROUTING SNAT/RETURN + ACCEPT FORWARD idempotentes), `ExecStop` l’exécute avec `--cleanup`. Le `nftables.service` de la distribution reste désactivé. Démontage : `sudo systemctl disable --now pfsense-ha-lab-nat.service`, supprimer l’unité ainsi que `/etc/pfsense-ha-lab/cloud-nat.nft`, `cloud-nat-load.sh` et le dispatcher, puis `sudo systemctl daemon-reload` |
| `90-pfsense-ha-lab-nat` | Dispatcher NetworkManager installé dans `/etc/NetworkManager/dispatcher.d/` (0755) : sur `up`, `dhcp4-change` ou `connectivity-change`, il journalise l’interface/événement et exécute `systemctl reload pfsense-ha-lab-nat.service` (au mieux), afin que la source SNAT explicite suive un nouveau bail DHCP de l’uplink ; les autres événements sont ignorés (#108) |
| `provision/` | Auxiliaires de provisionnement reconstruits et commités en M1 (#11) : préparation d’images, installation unattended par série, téléchargement/restauration GUI et génération des configs de base, runner SSH ; voir `provision/README.fr.md` |
| `golden/` | Pilote de l’état golden de M1 (`golden.py`) : `start` → `verify` → `export-configs` → `snapshot` pour FW1/FW2 ; voir `golden/README.fr.md` |

## Choix de modèle non négociables (voir le protocole de recherche)

- Type d'interface **bridge**, jamais macvtap/direct — CARP sur macvtap est
  rapporté cassé ; les ponts Linux transmettent correctement les battements
  multicast.
- Aucun `macTableManager="libvirt"` nulle part — il peut casser le multicast
  et les changements de MAC initiés par l'invité (MAC virtuelles CARP).
- Ordre des NIC identique sur les deux domaines : WAN, LAN, SYNC. La
  synchronisation XMLRPC le suppose.
- `make check` applique ce contrat de modèle (`tools/check_repo.py` : nom, ordre/ponts/MAC des NIC, slots PCI 4/5/6 + disque 7, série) et l’appariement récursif `infra/**/README.{en,fr}.md` (`tools/check_i18n.py`).
- Le disque et les NIC virtio sont épinglés aux slots 7/4/5/6 du bus 0 :
  le noyau allégé de pfSense n’énumère aucun périphérique virtio/e1000
  derrière les ports racines PCIe q35 (voir le journal de bord, 2026-12-14).
- Les chemins disque/ISO pointent vers `/var/lib/libvirt/images/`, y compris
  l’ISO unattended reconstruite `pfSense-CE-2.7.2-unattended.iso`. Le labo
  utilise pfSense CE **2.7.2** (et non 2.9.x, qui exigeait un compte Netgate
  Store ; l’écart est consigné dans `docs/fr/03-build-log.md`).

## État du labo (2026-12-15)

- FW1/FW2 sont installées avec leurs configurations de base (restaurées via
  la GUI ; les deux GUI ont répondu HTTP 200 sur le LAN). Détails :
  `docs/fr/03-build-log.md`.
- **M1 est terminé/vérifié en conditions réelles (2026-12-15 ; #9–#12 clos).**
  Note historique : le réseau hôte d'avant M1 était éphémère et perdu lors du
  redémarrage du 2026-12-15 (domaines persistés, arrêtés) ; la récupération
  (#9–#12) est désormais livrée. Run golden : `verify` de `golden.py` 10 PASS /
  0 FAIL / 0 SKIP (GUI 200, ordre des NIC WAN/LAN/SYNC, hostname SSH + IP des
  interfaces) ; sauvegardes de configuration hors du dépôt vers
  `/home/nkz/.local/share/pfsense-ha-lab/backups/20261215T102415Z` (0700/0600,
  `SHA256SUMS` vérifié) ; les snapshots golden `fw1-clean` (fw1), `fw2-clean`
  (fw2) et `fw-clean` (les deux domaines) existent. Les VM ont été laissées à
  l'arrêt. Il n'existe encore ni expériences ni runs de preuve dans
  `results/raw/`.
- La persistance du réseau hôte est appliquée (M1 #9/#12) : profils
  NetworkManager `lab-br-lan`/`lab-br-sync`/`lab-br-cloud` + `lab-lan-shim`
  (macvlan sur `br-lan`, `10.10.20.2/24`) / `lab-cloud-shim` (`10.10.10.1/24`),
  tous en autoconnect avec STP/multicast snooping désactivés, plus
  `/etc/sysctl.d/99-pfsense-ha-lab.conf` (`ip_forward=1`,
  `bridge-nf-call-*=0` et `br_netfilter` dans modules-load.d), via
  `host-bridges.sh` / `root-bootstrap.sh` — voir le
  [runbook host-network](../../docs/fr/runbooks/host-network.md). La commande
  `sudo ".../infra/kvm/root-bootstrap.sh"` sans argument et à périmètre limité
  a été exécutée avec succès (sudoers au chemin exact seul ; réexécution
  idempotente). Avec les VM à l'arrêt, les ponts sont en `DOWN`/`NO-CARRIER`
  et les shims en `LOWERLAYERDOWN` jusqu'à ce qu'une VM fournisse une
  porteuse, puis se reconnectent automatiquement. Un test en conditions
  réelles de persistance après redémarrage de l'hôte reste à faire
  (profils/sysctl persistés ; pas encore de preuve complète de redémarrage
  G1). Les règles NAT/firewall restent M2 (#13/#14 ensuite).

Définir un domaine à partir d’un modèle (déjà utilisé pour les installations
FW1/FW2) : `virsh define domain-fw1.xml`.
