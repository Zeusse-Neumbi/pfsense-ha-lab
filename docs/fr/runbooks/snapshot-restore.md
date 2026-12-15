# Procédure — Snapshots

Points de contrôle canoniques (snapshots libvirt/qcow2) :

| Snapshot | Signification |
|---|---|
| `fw1-clean`, `fw2-clean` | Configuration de base vérifiée par nœud (état doré M1 ; **non** capturée à l'installation fraîche — les configurations de base ont déjà été appliquées sur disque) |
| `fw-clean` | Point de contrôle de la paire sur les deux nœuds : ordre d'interfaces identique, IP de base uniques par nœud (même état doré M1 vérifié) |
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

Les points de contrôle dorés M1 (`fw1-clean`, `fw2-clean`, `fw-clean`
sur les deux nœuds) sont créés par
[`infra/kvm/golden/golden.py`](../../../infra/kvm/golden/README.fr.md) :
lancer `start -> verify -> export-configs -> snapshot` depuis la
racine du dépôt. `snapshot` arrête gracieusement les VM d'abord,
ignore les noms existants (idempotent), liste les snapshots ensuite,
et laisse les VM éteintes (relancer `start` pour les rallumer).
Exporter `config.xml` d'abord — un snapshot n'est pas une
sauvegarde — et ne consigner que son SHA-256 dans le journal de bord
(voir le README doré pour l'emplacement des sauvegardes).

> Remarque : pour un utilisateur non-root, un `virsh` nu utilise par défaut
> `qemu:///session` et n'affiche aucun domaine système ; les domaines du lab
> sont sur `qemu:///system`, donc toujours passer `-c qemu:///system` (ou
> définir `LIBVIRT_DEFAULT_URI=qemu:///system`).

Règles : snapshot seulement depuis un état connu ; restaurer `ha-working`
avant chaque run d'expérience ; un snapshot n'est pas une sauvegarde —
exporter aussi `config.xml` (chiffré, ignoré par Git) à chaque porte et
consigner son SHA-256 dans le journal de bord.
