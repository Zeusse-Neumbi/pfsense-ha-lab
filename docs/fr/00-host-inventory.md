# 00 — Inventaire de l'hôte (préliminaire, Phase 0)

Statut : **mesure préliminaire d'amorçage** du 2026-12-12, avant toute
installation. L'achèvement de la Phase 0 exige de relancer `make inventory`
après l'installation de KVM/libvirt et d'Ansible (aucun téléchargement n'a
encore été effectué).

| Fait | Valeur observée |
|---|---|
| RAM | 15 Gio au total (≈6,8 Gio disponibles au moment de la mesure) — satisfait la décision ≥ 8 Go |
| Swap | 29 Gio (inutilisé) |
| Espace libre sur `/home` | **13 Go libres, 96 % utilisé — CRITIQUE** |
| `/dev/kvm` | présent (`crw-rw----+ root kvm`) |
| `docker` | présent (`/usr/bin/docker`) |
| `make`, `python3` | présents |
| `virsh` (libvirt) | **absent — à installer en Phase 0/1 (non fait dans le squelette)** |
| `ansible` | **absent — à installer en Phase 0/8 (non fait dans le squelette)** |
| VirtualBox (`VBoxManage`) | absent — inutile pour la voie KVM |

## Implications consignées pour la construction

1. **Le disque est la contrainte forte**, pas la RAM. Deux images pfSense en
   qcow2 *thin* de 12 Go planifiées ne devraient consommer que quelques Go
   chacune après installation, mais le budget de 13 Go libres doit être
   revérifié avant de créer les images, et les anciennes captures doivent
   être purgées (les pcap sont ignorés par Git par défaut).
2. Le nombre de cœurs CPU et le choix exact de distribution /
   NetworkManager-vs-networkd restent à consigner ici en Phase 0 — ils
   décident comment les ponts seront persistés.
3. Le périphérique KVM existe : la voie KVM est viable ; l'absence de
   `virsh` est un manque d'outillage, pas de matériel.

## Commandes utilisées (lecture seule)

```bash
free -h; df -h .; ls -l /dev/kvm
command -v virsh docker ansible make python3 VBoxManage
make inventory   # mêmes faits, depuis la racine du dépôt
```
