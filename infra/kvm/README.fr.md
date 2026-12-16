# infra/kvm — Couche KVM/libvirt

[English](README.en.md)

| Fichier | Rôle |
|---|---|
| `domain-fw1.xml` / `domain-fw2.xml` | Modèles de domaine libvirt : machine `q35`, 1 vCPU, 2 Go de RAM, ISO unattended pfSense CE 2.7.2 sur CD-ROM SATA, disque virtio + 3 NIC virtio épinglés aux slots PCI hérités 7 (disque) et 4/5/6 (WAN/LAN/SYNC) du bus 0, démarrage `hd` puis `cdrom`, `<cpu mode='host-passthrough'>`, série + console (pty), graphiques VNC |
| `build-unattended-iso.sh` | Reconstruit une ISO pfSense CE 2.7.2 pour une installation sans surveillance : corrige `rc.local`/`auto`, remplace `scriptedpart` par celui de FreeBSD 14.1, et ajoute dans loader.conf la console série (`comconsole,vidconsole`) ainsi que les chargements de modules virtio/e1000 (`virtio_load`, `virtio_pci_load`, `virtio_blk_load`, `if_vtnet_load`, `if_em_load`). Exige `xorriso`, `growisofs`, `curl`, `xz` ; télécharge l’ISO boot-only FreeBSD 14.1 depuis le miroir d’archive sauf si `FREEBSD_ISO` est défini |
| `host-bridges.sh` | Réseau hôte persistant via NetworkManager. **Vérification seule par défaut** (affiche les commandes planifiées, ne change rien ; `--help` affiche l’usage). `--apply` exige root + `LAB_CONFIRM=YES`, se sérialise avec `flock` (`/run/lock/pfsense-ha-lab.lock`) ; crée/met à jour `lab-br-lan`/`lab-br-sync`/`lab-br-cloud` + `lab-lan-shim`/`lab-cloud-shim` (autoconnect, STP/multicast-snooping désactivés, `br-sync` sans adresse), persiste `ip_forward`, puis sonde jusqu’à ~15 s et vérifie l’état réel ainsi que les propriétés persistantes des profils (`macvlan.mode` accepte la valeur parsable `2` ou `bridge`) |
| `root-bootstrap.sh` | Unique point d’entrée root relu (aucun argument accepté) : installe les paquets hôte manquants (dont `qemu-system-x86`, `network-manager`, `iproute2`, `procps`, `util-linux`, `debconf` ; pré-amorçage via `debconf-set-selections` si présent), se sérialise avec `flock`, exécute `host-bridges.sh --apply`, persiste le forwarding, vérifie ; journalise dans `/var/log/pfsense-ha-lab-bootstrap.log`. Seul chemin sudo sans mot de passe (sudoers restreint, sans argument) — voir le runbook host-network |
| `cloud-nat.nft` | Masquerade nftables pour le segment cloud (NAT hôte via `cloud-shim`) |
| `provision/` | Auxiliaires de provisionnement reconstruits (préparation d’images, installation unattended par série, téléchargement/restauration GUI et génération des configs de base, runner SSH) ; voir `provision/README.fr.md` |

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
- Aucun snapshot n’a encore été pris, et le réseau hôte (ponts/shims/nft/
  iptables) était éphémère et perdu lors du redémarrage du 2026-12-15 —
  les domaines libvirt ont persisté mais étaient arrêtés. La récupération
  est suivie dans les issues #9–#12 et #13/#14.
- La persistance du réseau hôte est désormais scriptée (M1 #9/#12) :
  profils NetworkManager (autoconnect) + sysctl forwarding via
  `host-bridges.sh` / `root-bootstrap.sh` — voir le
  [runbook host-network](../../docs/fr/runbooks/host-network.md).
  Exécuter la commande unique
  `sudo ".../infra/kvm/root-bootstrap.sh"` (sans argument) pour
  l’appliquer sur l’hôte ; les règles NAT/firewall restent M2 (#13).

Définir un domaine à partir d’un modèle (déjà utilisé pour les installations
FW1/FW2) : `virsh define domain-fw1.xml`.
