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

## Créer un point de contrôle

Créer les points de paire sur les **deux** nœuds depuis le même état
vérifié (exemple : la référence `ha-working`) :

```bash
virsh -c qemu:///system snapshot-list fw1
virsh -c qemu:///system snapshot-list fw2
virsh -c qemu:///system snapshot-create-as fw1 ha-working "CARP up, FW1 MASTER"
virsh -c qemu:///system snapshot-create-as fw2 ha-working "CARP up, FW2 BACKUP"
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

## Restaurer un point de contrôle (procédure de paire — jamais un seul nœud)

> Revenir seulement `fw1` à un point de paire pendant que `fw2` reste
> sur un autre état désynchronise la paire. Les snapshots de paire
> (`fw-clean`, `pfsync-on`, `xmlrpc-on`, `ha-working`,
> `services-ready`, …) doivent toujours être revertés sur les **deux**
> nœuds, les deux VM éteintes.

```bash
# 1. Éteindre les DEUX nœuds d'abord (gracieusement ; attendre 'shut off').
virsh -c qemu:///system shutdown fw1
virsh -c qemu:///system shutdown fw2
virsh -c qemu:///system domstate fw1   # shut off
virsh -c qemu:///system domstate fw2   # shut off

# 2. Reverter le point de paire sur fw1 ET fw2.
virsh -c qemu:///system snapshot-revert fw1 fw-clean
virsh -c qemu:///system snapshot-revert fw2 fw-clean

# 3. Redémarrer la paire et vérifier.
/usr/bin/python3 infra/kvm/golden/golden.py start
/usr/bin/python3 infra/kvm/golden/golden.py verify
```

Alternative par nœud seul (retour volontaire d'un seul nœud) : reverter
`fw1-clean` sur `fw1` **et** `fw2-clean` sur `fw2`, toujours les deux
VM éteintes, puis `golden.py start`. Ne pas mélanger le snapshot clean
d'un nœud avec le snapshot de paire de l'autre.

> Remarque : pour un utilisateur non-root, un `virsh` nu utilise par défaut
> `qemu:///session` et n'affiche aucun domaine système ; les domaines du lab
> sont sur `qemu:///system`, donc toujours passer `-c qemu:///system` (ou
> définir `LIBVIRT_DEFAULT_URI=qemu:///system`).

Règles : snapshot seulement depuis un état connu ; éteindre les deux
nœuds et reverter le point de paire (`ha-working` avant chaque run
d'expérience) sur les **deux** nœuds, puis démarrer ; un snapshot n'est
pas une sauvegarde — exporter aussi `config.xml` à chaque porte et
consigner son SHA-256 dans le journal de bord. Ces sauvegardes exportées
sont des fichiers **en clair** (mode `0600`, répertoires parents `0700`)
conservés hors du dépôt sous `~/.local/share/pfsense-ha-lab/`
(`$XDG_DATA_HOME/pfsense-ha-lab/...` : `configs/` par les helpers de
provisionnement, `backups/<horodatage UTC>/` par
`golden.py export-configs`) et ignorés par Git — ils ne sont **pas
chiffrés**, ce sont leurs permissions et leur emplacement qui les protègent.
