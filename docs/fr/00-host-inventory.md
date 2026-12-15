# 00 — Inventaire de l'hôte (vérifié le 2026-12-15)

Statut : **mesure vérifiée du 2026-12-15**, après l'installation de
KVM/libvirt, Docker et Ansible et la création des VM pfSense. Elle remplace
la mesure préliminaire d'amorçage de la Phase 0 du 2026-12-12, dont les
valeurs ne sont rappelées ci-dessous que lorsque elles ont matériellement
changé (esprit append-only : les valeurs antérieures sont consignées, jamais
réécrites en silence). Suivi de remédiation : #1, #2, #8, #9–#12 (voir
[`05-remediation-plan.md`](05-remediation-plan.md)).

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
| Élévation de privilèges | `sudo` exige un mot de passe ; `pkexec` ne fonctionne que via un dialogue polkit graphique — goulot opérationnel pour les constructions unattended (voir remédiation #12) |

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

## État de virtualisation (libvirt système)

- L'URI `virsh` par défaut est `qemu:///session` (vide). Les domaines du labo
  sont dans l'instance **système** : utiliser `virsh -c qemu:///system`.
- Les domaines **`fw1` et `fw2` sont définis, à l'arrêt, sans démarrage
  automatique, sans snapshots** (`virsh -c qemu:///system list --all`).
- Les images disque existent :
  `/var/lib/libvirt/images/pfsense-ha-fw1.qcow2` et `pfsense-ha-fw2.qcow2`
  — 12 Gio virtuels chacune, 1,69 Gio alloués chacune. Des copies ISO se
  trouvent aussi dans `/var/lib/libvirt/images`.
- L'arbre de travail du dépôt totalise ~3,0G, ISO ignorées par Git et ISO de
  diagnostic comprises — candidat au nettoyage, pas un blocage (voir #8).

## État du réseau du labo (après redémarrage)

**Actuellement absent.** `br-lan`, `br-cloud`, `br-sync`, `lan-shim` et
`cloud-shim` n'existent pas ; Docker n'a que les réseaux par défaut
`bridge`/`host`/`none` ; aucun conteneur du labo ne tourne. `ip_forward=1`.
C'est la perte d'état éphémère consignée dans le plan de remédiation (§1) :
les définitions persistées relèvent des #9/#11, pas d'une remesure.

## Connectivité externe (hôte)

- Le Wi-Fi hôte `wlp0s20f3` détient la route par défaut :
  `10.10.0.65/22` via `10.10.0.1`. L'adresse de l'hôte diffère de la session
  antérieure — le DHCP du campus est dynamique, dépendance externe hors du
  contrôle du labo ; rien dans la conception du labo ne doit la coder en dur.

## Implications consignées pour la construction

1. **Les contraintes fortes sont désormais la persistance/reproductibilité
   et l'automatisation privilégiée — pas le disque ni la RAM.** Les ponts, le
   NAT et les scripts auxiliaires créés interactivement au cours d'une
   session n'ont pas survécu au redémarrage ; tout doit être recréé depuis
   des scripts versionnés et idempotents (#9, #11) exécutés via le bootstrap
   root unique et relu (#12). Les dialogues polkit graphiques (`pkexec`) ne
   peuvent pas faire partie d'une construction unattended ou répétable.
2. **Les VM sont récupérables, pas perdues.** Domaines, disques et
   configurations pfSense de base existent dans libvirt système ; ce qui
   manque, ce sont les snapshots golden (`fw1-clean`/`fw2-clean`/`fw-clean`,
   #10) — les prendre avant tout nouvel changement, et utiliser explicitement
   `virsh -c qemu:///system` (l'URI de session par défaut est vide et trompeuse).
3. **Les manques d'outillage qui avaient façonné la Phase 0 sont comblés.**
   KVM/libvirt 10.0.0, Docker 29.10.1, Ansible 2.22.1 + `pfsensible.core`
   0.8.0, et les outils de capture/lint sont tous présents ; le travail
   d'outillage restant concerne le chemin NAT cloud (#13) et les prérequis
   Ansible sur les invités pfSense (#14), suivis dans le plan.
4. **La marge disque est confortable mais partagée.** `/` dispose de 95G
   disponibles et `/home` de 48G (81 % utilisé) ; l'empreinte de ~3,0G
   (arbre de travail/ISO) est un candidat au nettoyage au titre de #8, pas
   une contrainte pour créer des snapshots.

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
docker network ls; docker ps -a
systemctl is-active NetworkManager systemd-networkd docker libvirtd; \
  systemctl is-enabled docker libvirtd nftables
make inventory   # mêmes faits, depuis la racine du dépôt
```
