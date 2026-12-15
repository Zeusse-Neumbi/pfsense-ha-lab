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

Les points de contrôle dorés M1 (`fw1-clean` sur fw1, `fw2-clean` sur
fw2, et `fw-clean` sur les deux nœuds) sont créés par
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
> nœuds. Pour les snapshots à l'arrêt, les deux VM sont éteintes
> d'abord (ci-dessous) ; pour les snapshots pris VM en marche, voir
> « Restaurer un snapshot actif » ci-dessous. **Aucun des deux nœuds
> ne doit démarrer (ni reprendre) avant que les DEUX revert aient
> réussi.**

```bash
# 1. Éteindre les DEUX nœuds d'abord (gracieusement ; attendre 'shut off').
virsh -c qemu:///system shutdown fw1
virsh -c qemu:///system shutdown fw2
test "$(virsh -c qemu:///system domstate fw1)" = "shut off" &&
test "$(virsh -c qemu:///system domstate fw2)" = "shut off" &&

# 2. Reverter le point de paire sur fw1 ET fw2. La chaîne && s'arrête
#    ici si l'un des revert échoue : ne rien démarrer (voir la
#    récupération ci-dessous).
virsh -c qemu:///system snapshot-revert fw1 fw-clean &&
virsh -c qemu:///system snapshot-revert fw2 fw-clean &&

# 3. Redémarrer la paire et vérifier (atteint seulement si les deux
#    revert ci-dessus ont réussi).
/usr/bin/python3 infra/kvm/golden/golden.py start &&
/usr/bin/python3 infra/kvm/golden/golden.py verify
```

Si un test `domstate` échoue seulement parce qu'un arrêt gracieux
est encore en cours, attendre `shut off` et revérifier ; ne pas
passer à l'étape 2 tant que les deux tests ne réussissent pas.

**Si l'un des revert échoue — STOP, ne démarrer aucun nœud.** Ne pas
lancer `golden.py start` : il démarrerait les deux nœuds dans des
états différents. Récupération :

1. Laisser/garder les deux nœuds **à l'arrêt** (le nœud dont le
   revert a réussi reste à l'arrêt ; vérifier `domstate` sur les
   deux).
2. Lancer `snapshot-list` sur les deux et lire l'erreur `virsh` en
   échec ; vérifier que le point de contrôle visé existe sur le
   nœud dont le revert a échoué (noms par nœud : `fw1-clean`
   seulement sur fw1, `fw2-clean` seulement sur fw2 ; `fw-clean`
   sur les deux).
3. Corriger la cause, puis terminer **chaque revert en attente**
   avant de démarrer l'un ou l'autre nœud : réessayer le revert en
   échec **et tout revert sauté par la chaîne `&&`** — p. ex. si le
   revert de fw1 a échoué, celui de fw2 n'a jamais été tenté, même
   si les deux nœuds peuvent indiquer `shut off`. Relancer
   `snapshot-revert` pour les deux nœuds (au minimum le revert en
   échec et chaque revert sauté), puis revérifier l'état des deux
   nœuds avant de démarrer la paire. Ne jamais laisser un revert
   sauté en attente en démarrant l'autre nœud.
4. Si la paire ne peut pas être complétée ainsi (p. ex. point de
   contrôle manquant sur un nœud), laisser les deux nœuds à l'arrêt
   et restaurer la paire par une autre voie vérifiée sur les
   **deux** nœuds — p. ex. restaurer les sauvegardes `config.xml`
   exportées, ou recréer le point de paire depuis le même état
   vérifié sur les deux nœuds. Ne jamais démarrer une paire
   désaccordée. La restauration GUI `pfrestore.py` exige un nœud
   *en marche* : restaurer donc les sauvegardes **un nœud à la
   fois, isolé** : garder l'autre nœud à l'arrêt pendant toute
   l'opération (aucun pair de synchronisation/CARP/XMLRPC ne
   tourne ; `br-sync` n'a aucune interface hôte, donc aucun trafic
   de synchronisation vers un pair éteint), démarrer **seulement**
   le nœud cible avec `virsh -c qemu:///system start fwX` (jamais
   `golden.py start`, qui démarre les deux), attendre que son GUI
   soit joignable, lancer `pfrestore.py` pour ce seul nœud (pour
   une réponse ambiguë, sa relecture de vérification exige en
   outre un HTTPS à TLS vérifié — passer `--ca-file`), attendre
   tout redémarrage déclenché et vérifier le nœud, puis **éteindre
   à nouveau le nœud cible et confirmer `shut off` avant de toucher
   l'autre nœud** — ne jamais laisser un nœud restauré tourner face
   à un pair non restauré. Répéter pour le second nœud avec sa
   propre sauvegarde. Seulement lorsque **les deux** nœuds sont
   restaurés et vérifiés et tous deux éteints, démarrer la paire
   ensemble (`golden.py start`, puis `verify`).

### Restaurer un snapshot actif (VM en marche), p. ex. `ha-working`

Les snapshots créés pendant que les VM tournent (`ha-working`
ci-dessus) sont *actifs* : un revert simple reprendrait fw1
immédiatement, avant le revert de fw2. Reverter les deux **en
pause** à la place, et ne reprendre qu'après la réussite des deux
revert :

```bash
virsh -c qemu:///system snapshot-revert --paused fw1 ha-working &&
virsh -c qemu:///system snapshot-revert --paused fw2 ha-working &&
test "$(virsh -c qemu:///system domstate fw1)" = "paused" &&
test "$(virsh -c qemu:///system domstate fw2)" = "paused" &&

# Seulement maintenant, les deux revert terminés, reprendre la paire
# et vérifier (ne pas utiliser `golden.py start` sur des domaines
# en pause).
virsh -c qemu:///system resume fw1 &&
virsh -c qemu:///system resume fw2 &&
/usr/bin/python3 infra/kvm/golden/golden.py verify
```

Si l'un des revert en pause échoue, appliquer la même règle
STOP/récupération : ne reprendre **aucun** des deux nœuds, garder le
nœud reverté avec succès en pause, corriger la cause, puis
terminer **chaque revert en attente** avant de reprendre l'un ou
l'autre nœud — réessayer le revert en échec **et tout revert sauté
par la chaîne `&&`** (p. ex. si le revert `--paused` de fw1 a
échoué, fw2 n'a jamais été tenté ; relancer le revert `--paused`
déjà réussi est sans danger et simplifie la chaîne : relancer les
deux), et ne reprendre la paire que lorsque les deux revert ont
réussi et que les deux domaines indiquent `paused`. Si le nœud
reverté avec succès a été **éteint** au lieu d'être laissé en
pause, `virsh resume` ne peut pas le reprendre : relancer d'abord
`snapshot-revert --paused` **à nouveau** pour ce nœud (cela le
ramène au point de contrôle à l'état en pause), et seulement
alors — les deux revert réussis et les deux nœuds `paused` —
reprendre la paire.

Alternative par nœud seul (retour volontaire d'un seul nœud) : reverter
`fw1-clean` sur `fw1` **et** `fw2-clean` sur `fw2`, toujours les deux
VM éteintes, puis `golden.py start` — si l'un des revert échoue,
s'arrêter et ne démarrer aucun des deux (voir la récupération
ci-dessus). Ne pas mélanger le snapshot clean d'un nœud avec le
snapshot de paire de l'autre.

> Remarque : pour un utilisateur non-root, un `virsh` nu utilise par défaut
> `qemu:///session` et n'affiche aucun domaine système ; les domaines du lab
> sont sur `qemu:///system`, donc toujours passer `-c qemu:///system` (ou
> définir `LIBVIRT_DEFAULT_URI=qemu:///system`).

Règles : snapshot seulement depuis un état connu ; reverter le point
de paire (`ha-working` avant chaque run d'expérience) sur les
**deux** nœuds — snapshots à l'arrêt avec les deux nœuds éteints,
snapshots actifs avec `--paused` — et ne démarrer/reprendre aucun
nœud avant la réussite des deux revert ; un snapshot n'est
pas une sauvegarde — exporter aussi `config.xml` à chaque porte et
consigner son SHA-256 dans le journal de bord. Ces sauvegardes exportées
sont des fichiers **en clair** (mode `0600`, répertoires parents `0700`)
conservés hors du dépôt sous `~/.local/share/pfsense-ha-lab/`
(`$XDG_DATA_HOME/pfsense-ha-lab/...` : `configs/` par les helpers de
provisionnement, `backups/<horodatage UTC>/` par
`golden.py export-configs`) et ignorés par Git — ils ne sont **pas
chiffrés**, ce sont leurs permissions et leur emplacement qui les protègent.
