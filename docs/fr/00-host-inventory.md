# 00 — Inventaire de l'hôte (vérifié le 2026-12-15)

Statut : **mesure vérifiée du 2026-12-15**, après l'installation de
KVM/libvirt, Docker et Ansible, la création des VM pfSense et l'application
de M1 (réseau hôte persistant, bootstrap root à périmètre limité, scripts de
provisioning et snapshots/sauvegarde golden — voir `03-build-log.md`). Elle
remplace la mesure préliminaire d'amorçage de la Phase 0 du 2026-12-12, dont
les valeurs ne sont rappelées ci-dessous que lorsque elles ont
matériellement changé (esprit append-only : les valeurs antérieures sont
consignées, jamais réécrites en silence). Suivi de remédiation : #1, #2, #8 ;
M0 et M1 sont terminés et #9–#12 sont clos (suite : M2, #13/#14 ; voir
[`05-remediation-plan.md`](05-remediation-plan.md)). Un test en conditions
réelles de persistance après redémarrage de l'hôte n'a pas encore été
exécuté : les profils NetworkManager et le fichier sysctl sont persistés,
mais cette preuve par redémarrage reste à faire.

## Système hôte

| Fait | Valeur observée (2026-12-15) |
|---|---|
| OS / noyau | Ubuntu 24.04.5 LTS, noyau `6.14.0-37-generic`, `x86_64` |
| Nom d'hôte | `nkz-HP-ProBook` |
| CPU | 4 CPU logiques |
| RAM | 15 Gio au total (9,3 Gio disponibles, 6,0 Gio utilisés au moment de la mesure) |
| Swap | 29 Gio, inutilisé |
| Disque `/` | 183G au total, 95G disponibles (46 % utilisé) |
| Disque `/home` | 254G au total, 48G disponibles (81 % utilisé) |
| `/dev/kvm` | présent : `crw-rw----+ root kvm` |
| Groupes de l'utilisateur `nkz` | `libvirt`, `docker`, `kvm`, `vboxusers` (entre autres) |
| Élévation de privilèges | `sudo` en général exige un mot de passe et `pkexec` ne fonctionne que via un dialogue polkit graphique, mais M1 (#12, exécuté) a ajouté le drop-in à périmètre limité `/etc/sudoers.d/90-pfsense-ha-lab` : sudo sans mot de passe pour le seul chemin exact sans argument `infra/kvm/root-bootstrap.sh` (aucun `NOPASSWD:ALL`, aucun `pkexec` dans le chemin de construction) ; la réexécution est idempotente |

Comparaisons antérieures (2026-12-12) : `/home` avait alors **13 Go libres,
96 % utilisé**. Le disque n'est **plus la contrainte forte** ; la RAM
satisfait toujours la décision ≥ 8 Go.

## Outillage présent

| Outil | Constat |
|---|---|
| `virsh` / QEMU-KVM / libvirt | présents, libvirt **10.0.0** ; `virt-install`, `qemu-img` présents |
| `docker` | **29.10.1**, service actif et enabled |
| `ansible` | `ansible-core` **2.22.1** (`~/.local/bin`) + collection `pfsensible.core` **0.8.0** |
| VirtualBox | `/usr/bin/VBoxManage` présent |
| Réseau / capture | `nftables` 1.0.9, `iptables`, `tcpdump`, `iperf3`, `tshark` présents |
| Média / lint / runtimes | `xorriso`, `growisofs`, `shellcheck` 0.9.0, `ruff` 0.12.0, `python` 3.13.9, `make` présents |
| Services | NetworkManager actif ; `systemd-networkd` inactive ; service `nftables` disabled ; `docker` et `libvirtd` enabled |

Antérieur (2026-12-12) : `virsh` et `ansible` étaient absents, et
`VBoxManage` aussi. Ces trois manques sont comblés sur la voie KVM choisie.
Le bootstrap root de M1 (#12, exécuté avec succès) a installé les paquets
hôte manquants, dont `python3-paramiko` et `python3-requests` (importabilité
vérifiée avec `/usr/bin/python3`) ; sa réexécution est idempotente.

## État de virtualisation (libvirt système)

- L'URI `virsh` par défaut est `qemu:///session` (vide). Les domaines du labo
  sont dans l'instance **système** : utiliser `virsh -c qemu:///system`.
- Les domaines **`fw1` et `fw2` sont définis, à l'arrêt, sans démarrage
  automatique** (`virsh -c qemu:///system list --all`). Ils ont été laissés à
  l'arrêt après le run golden de M1. **Les snapshots golden existent désormais
  sur les deux domaines :** `fw1-clean` et `fw-clean` sur fw1, `fw2-clean` et
  `fw-clean` sur fw2 (créés à l'arrêt, le 2026-12-15 ; voir `03-build-log.md`).
  La vérification golden a réussi à 10/10 (0 FAIL, 0 SKIP : GUI en HTTP 200,
  ordre des NIC WAN/LAN/SYNC, hostname SSH et IP des interfaces). Les
  sauvegardes de configuration ont été exportées **hors du dépôt** vers
  `/home/nkz/.local/share/pfsense-ha-lab/backups/20261215T102415Z`
  (répertoire mode 0700, fichiers 0600, `SHA256SUMS` vérifié ; SHA-256 fw1
  `bea1860912085f9686e9b1e8aa1a028fa53a432183d761845f351454feb41c50`, fw2
  `a30eca96bb0d36eeb865973f53af4c03a93233f16b0a105eea983f0517db6b18`).
  Note historique : avant M1, après le redémarrage du 2026-12-15, il n'y
  avait ni snapshots ni sauvegardes de configuration exportées — ce manque
  est désormais comblé par #10.
- Les images disque existent :
  `/var/lib/libvirt/images/pfsense-ha-fw1.qcow2` et `pfsense-ha-fw2.qcow2`
  — 12 Gio virtuels chacune, 1,69 Gio alloués chacune. Des copies ISO se
  trouvent aussi dans `/var/lib/libvirt/images`.
- L'arbre de travail du dépôt totalise ~3,0G, ISO ignorées par Git et ISO de
  diagnostic comprises — candidat au nettoyage, pas un blocage (voir #8).

## État du réseau du labo (persistant, M1)

**Les profils NetworkManager persistants sont présents** (#9, appliqués par
le bootstrap root exécuté #12 ; provisioning commité sous
`infra/kvm/provision/` et scripts réseau dans `infra/kvm/`) :
`lab-br-lan`/`br-lan`, `lab-br-sync`/`br-sync`, `lab-br-cloud`/`br-cloud`,
`lab-lan-shim` (`lan-shim`, macvlan sur `br-lan`, statique `10.10.20.2/24`) et
`lab-cloud-shim` (`cloud-shim`, macvlan sur `br-cloud`, statique
`10.10.10.1/24`) — tous en `autoconnect=yes`, STP et multicast snooping
désactivés. `/etc/sysctl.d/99-pfsense-ha-lab.conf` persiste
`net.ipv4.ip_forward=1` (vérifié : `ip_forward=1`). Avec les deux VM à
l'arrêt, les ponts sont présents mais en `DOWN`/`NO-CARRIER` et les shims
sont en `LOWERLAYERDOWN`/`unavailable` sans adresse `inet` jusqu'à ce qu'une
NIC de VM fournisse une porteuse ; un démarrage test de fw1 seul a reconnecté
automatiquement les deux shims avec leurs IP de profil en quelques secondes
(fw1 a ensuite été réarrêtée). Aucun conteneur du labo ne tourne — les
conteneurs satellites approuvés dans l'architecture hybride (décision #17)
sont toujours non déployés. Le NAT hôte n'est **pas encore** créé (M2, #13).
Un test en conditions réelles de persistance après redémarrage de l'hôte n'a
pas encore été exécuté : les profils et le sysctl sont persistés, mais la
preuve complète de redémarrage G1 reste à faire.

Note historique : juste après le redémarrage de l'hôte du 2026-12-15, les
ponts/shims/NAT éphémères antérieurs et les auxiliaires de `/tmp` avaient été
perdus et le réseau du labo était absent ; M1 #9/#11/#12 les a remplacés par
les définitions persistées, pilotées par le dépôt, ci-dessus.

## Connectivité externe (hôte)

- Le Wi-Fi hôte `wlp0s20f3` détient la route par défaut :
  `10.10.0.65/22` via `10.10.0.1`. L'adresse de l'hôte diffère de la session
  antérieure — le DHCP du campus est dynamique, dépendance externe hors du
  contrôle du labo ; rien dans la conception du labo ne doit la coder en dur.

## Implications consignées pour la construction

1. **Les contraintes fortes sont désormais le NAT/la connectivité de M2 et
   la configuration HA de M3 — pas les bases de la persistance, le disque ni
   la RAM.** Les bases de persistance de M1 sont en place depuis des scripts
   versionnés et idempotents (#9, #11) appliqués via le bootstrap root unique
   et relu, sous sudo à périmètre limité (#12, exécuté ; aucun dialogue
   polkit graphique `pkexec` dans le chemin de construction). Ce qui bloque
   encore les revendications Internet/paquets, c'est le chemin NAT/Internet
   de l'hôte (#13) et ses prérequis pfSense (#14) ; ce qui bloque les
   revendications expérimentales, c'est la configuration HA (M3). Un point de
   persistance reste en attente : un test en conditions réelles du réseau
   après redémarrage de l'hôte (les profils/sysctl sont persistés, mais ce
   run de redémarrage n'a pas été fait), donc la preuve complète de
   redémarrage G1 ne doit pas encore être revendiquée.
2. **Les VM sont récupérables et l'état golden est capturé.** Domaines,
   disques et configurations pfSense de base existent dans libvirt système ;
   les snapshots golden `fw1-clean`/`fw2-clean`/`fw-clean` existent désormais
   sur les deux domaines (#10, vérifiés 10/10) avec des sauvegardes de
   configuration exportées hors du dépôt (hashes consignés dans le journal de
   bord). Restaurer depuis ces snapshots avant tout autre changement/
   expérience, et utiliser explicitement `virsh -c qemu:///system` (l'URI de
   session par défaut est vide et trompeuse). Laisser les VM à l'arrêt hors
   usage, comme après le run golden de M1.
3. **Les manques d'outillage qui avaient façonné la Phase 0 sont comblés.**
   KVM/libvirt 10.0.0, Docker 29.10.1, Ansible 2.22.1 + `pfsensible.core`
   0.8.0, et les outils de capture/lint sont tous présents ; le travail
   d'outillage restant concerne le chemin NAT cloud (#13) et les prérequis
   Ansible sur les invités pfSense (#14), suivis dans le plan.
4. **La marge disque est confortable mais partagée.** `/` dispose de 95G
   disponibles et `/home` de 48G (81 % utilisé) ; l'empreinte de ~3,0G
   (arbre de travail/ISO) est un candidat au nettoyage au titre de #8, pas
   une contrainte pour les snapshots/sauvegardes de M1 (prises hors du dépôt
   dans le répertoire de sauvegarde ci-dessus).

## Commandes utilisées (lecture seule)

```bash
hostname; uname -a; nproc; free -h; df -h / /home
ls -l /dev/kvm; id; groups
command -v virsh qemu-system-x86_64 virt-install qemu-img docker ansible \
  VBoxManage nft iptables tcpdump iperf3 tshark xorriso growisofs \
  shellcheck ruff python3 make
virsh --version; docker --version; ansible --version; nft --version
virsh -c qemu:///system list --all
virsh -c qemu:///system snapshot-list fw1; virsh -c qemu:///system snapshot-list fw2
ls -lh /var/lib/libvirt/images/
ip -br link; ip -br addr; ip route; sysctl net.ipv4.ip_forward
nmcli -g connection.autoconnect connection show lab-br-lan; \
  nmcli -f macvlan.mode,macvlan.parent,ipv4.addresses connection show lab-lan-shim; \
  nmcli -f macvlan.mode,macvlan.parent,ipv4.addresses connection show lab-cloud-shim
cat /etc/sysctl.d/99-pfsense-ha-lab.conf
ls -ld /home/nkz/.local/share/pfsense-ha-lab/backups/20261215T102415Z; \
  (cd /home/nkz/.local/share/pfsense-ha-lab/backups/20261215T102415Z && sha256sum -c SHA256SUMS)
docker network ls; docker ps -a
systemctl is-active NetworkManager systemd-networkd docker libvirtd; \
  systemctl is-enabled docker libvirtd nftables
make inventory   # mêmes faits, depuis la racine du dépôt
```
