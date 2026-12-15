# Procédure — Snapshots

Points de contrôle canoniques (snapshots libvirt/qcow2) :

| Snapshot | Signification |
|---|---|
| `fw1-clean`, `fw2-clean` | Installations fraîches, IP de base |
| `fw-clean` | Deux nœuds, ordre d'interfaces identique, IP uniques |
| `pfsync-on` | Règles SYNC + pfsync configurés sur les deux nœuds |
| `xmlrpc-on` | Synchronisation de configuration vérifiée |
| `ha-working` | VIP CARP actives : FW1 MASTER / FW2 BACKUP — **référence des expériences** |
| `services-ready` | NAT + Kea HA + DNS terminés |
| `ha-working-pfsync-off` | Dérivé de `ha-working`, pfsync désactivé (ablation E04) |

```bash
virsh -c qemu:///system snapshot-list fw1
virsh -c qemu:///system snapshot-create-as fw1 ha-working "CARP up, FW1 MASTER"
virsh -c qemu:///system snapshot-revert fw1 ha-working   # restauration à un instant donné
```

> Remarque : pour un utilisateur non-root, un `virsh` nu utilise par défaut
> `qemu:///session` et n'affiche aucun domaine système ; les domaines du lab
> sont sur `qemu:///system`, donc toujours passer `-c qemu:///system` (ou
> définir `LIBVIRT_DEFAULT_URI=qemu:///system`).

Règles : snapshot seulement depuis un état connu ; restaurer `ha-working`
avant chaque run d'expérience ; un snapshot n'est pas une sauvegarde —
exporter aussi `config.xml` (chiffré, ignoré par Git) à chaque porte et
consigner son SHA-256 dans le journal de bord.
