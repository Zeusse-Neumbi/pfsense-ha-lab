# Procédure — Snapshots

Points de contrôle canoniques (snapshots libvirt/qcow2) :

| Snapshot | Signification |
|---|---|
| `fw1-clean`, `fw2-clean` | Configuration de base vérifiée par nœud (état doré M1 ; **non** capturée à l'installation fraîche — les configurations de base ont déjà été appliquées sur disque). Elles précèdent le paquet sudo hors ligne (M2 #14) : en restaurer une seule retire le prérequis sudo d'Ansible. |
| `fw-clean` | Point de contrôle de la paire sur les deux nœuds : ordre d'interfaces identique, IP de base uniques par nœud (même état doré M1 vérifié ; précède aussi le paquet sudo hors ligne) |
| `ha-pre` | Point de contrôle de paire pris avant les changements HA de M3 (secours ; remplacé par `ha-working`) |
| `pfsync-on` | Règles SYNC + pfsync configurés sur les deux nœuds |
| `xmlrpc-on` | Synchronisation de configuration vérifiée |
| `ha-working` | HA M3 #15 vérifiée (2.7.2) : pfsync/XMLRPC/CARP actifs, FW1 MASTER / FW2 BACKUP. Point de paire pris **disk-only, les deux VM arrêtées gracieusement**, le 2026-12-16 ; **point de retour pré-CE-2.9.2** |
| `services-ready` | M3 #16 vérifié sur **CE 2.9.2 / FreeBSD 16** (2026-12-17) : Kea DHCPv4 HA, pool LAN, DNS via VIP, NAT sortant vers la VIP WAN ; conteneurs vérifiés. Point de paire pris **disk-only, les deux VM arrêtées gracieusement**, le 2026-12-17 ; **référence des expériences M4** |
| `services-ready-pfsync-off` | Dérivé de `services-ready` avec `e04-pfsync-off.yml` (pfsync désactivé ; cellule OFF de l'ablation E04). Vérifié au démarrage le 2026-12-18 avec la variante de porte `STEADY_STATE_PFSYNC=off` (17/17 PASS ; vérifie que la configuration pfsync est désactivée et que `pfsync0` n'a pas de `syncdev`) ; créé le 2026-12-18, **ne jamais le recréer sur place** |
| `services-ready-e07` | Dérivé de `services-ready` avec `e07-port-forward.yml` (port-forward VIP WAN vers web ; runs principaux E07 ; aussi restauré par le contrôle négatif r07, qui relie la règle à chaud à l'IP WAN physique). Vérifié au démarrage ; créé le 2026-12-17 |
| `services-ready-e07-phys` | Dérivé de `services-ready` pour le contrôle négatif E07 (forward lié à l'IP WAN physique de FW1 10.10.10.11 ; utilisé par r06, remplacé par r07). Vérifié au démarrage ; créé le 2026-12-17 |
| `services-ready-timingA` | Dérivé de `services-ready` pour le profil E08 A (advbase 1, skew FW1 1 / FW2 101). Vérifié au démarrage ; créé le 2026-12-17 |
| `services-ready-timingB` | Dérivé de `services-ready` pour le profil E08 B (advbase 2, skew 1/101). Vérifié au démarrage ; créé le 2026-12-17 |
| `services-ready-timingC` | Dérivé de `services-ready` pour le profil E08 C (advbase 1, skew FW1 100 / FW2 200). Vérifié au démarrage ; créé le 2026-12-17 |

> Réserve : les points de contrôle dorés précèdent le paquet sudo hors
> ligne (M2 #14). En restaurer un seul retire `pfSense-pkg-sudo` et casse le
> prérequis d'Ansible ; réinstaller le paquet épinglé avant de lancer
> Ansible. Les points M3 `ha-pre`, `ha-working` (2.7.2) et `services-ready`
> (2.9.2) ont été ajoutés à côté des snapshots dorés, qui sont restés
> intacts. Restaurer `ha-working` ramène la paire en 2.7.2 (sans Kea HA ni
> services) ; utiliser `services-ready` pour les runs M4. Les snapshots
> dérivés (`services-ready-pfsync-off`, `services-ready-e07*`,
> `services-ready-timing*`) sont **dérivés de
> `services-ready`** avec `e04-pfsync-off.yml` / `e07-port-forward.yml` /
> `e08-carp-profile.yml` — ne jamais les recréer sur place. Chacun a été
> vérifié au démarrage avec la porte d'état stable PASS : `pfsync syncok: 1`
> sur les deux nœuds pour les snapshots E07/E08, et pour la cellule E04
> ablatée la variante de porte `STEADY_STATE_PFSYNC=off` (pfsync attendu
> désactivé). L'application à
> chaud d'un profil E08 a laissé fw2 `syncok: 0` transitoirement, jusqu'à
> l'arrêt/snapshot et au redémarrage de la paire. Le contrôle négatif E07 r07
> restaure `services-ready-e07` et relie la règle à chaud à l'IP WAN physique ;
> `services-ready-e07-phys` (utilisé par r06 remplacé) est conservé mais n'est
> pas utilisé par r07.

## Créer un point de contrôle

Créer les points de paire sur les **deux** nœuds depuis le même état
vérifié, les deux VM éteintes pour un point disk-only (exemple : la
référence `ha-working`, créée le 2026-12-16) :

```bash
virsh -c qemu:///system snapshot-list fw1
virsh -c qemu:///system snapshot-list fw2
virsh -c qemu:///system snapshot-create-as fw1 ha-working "CARP up, FW1 MASTER"
virsh -c qemu:///system snapshot-create-as fw2 ha-working "CARP up, FW2 BACKUP"
```

`ha-working` (retour 2.7.2) et `services-ready` (référence 2.9.2) existent
déjà sur les deux nœuds ; ne pas les recréer sur place. Dériver un nouveau
nom pour un nouvel état depuis le point applicable. Les points de contrôle dorés M1
(`fw1-clean` sur fw1, `fw2-clean` sur
fw2, et `fw-clean` sur les deux nœuds) sont créés par
[`infra/kvm/golden/golden.py`](../../../infra/kvm/golden/README.fr.md) :
lancer `start -> verify -> export-configs -> snapshot` depuis la
racine du dépôt. `snapshot` arrête gracieusement les VM d'abord,
ignore les noms existants (idempotent), liste les snapshots ensuite,
et laisse les VM éteintes (relancer `start` pour les rallumer).
Exporter `config.xml` d'abord — un snapshot n'est pas une
sauvegarde — et ne consigner que son SHA-256 dans le journal de bord
(voir le README doré pour l'emplacement des sauvegardes).

## Restaurer un point de paire (snapshots à l'arrêt)

> Revenir seulement `fw1` à un point de paire pendant que `fw2`
> reste sur un autre état désynchronise la paire. Les snapshots de
> paire (`fw-clean`, `ha-pre`, `pfsync-on`, `xmlrpc-on`, `ha-working`,
> `services-ready`, …) doivent toujours être restaurés sur les
> **deux** nœuds. Pour les snapshots pris à l'arrêt, les deux VM
> sont éteintes d'abord (ci-dessous) ; pour les snapshots pris VM
> en marche, voir « Restaurer un snapshot actif » ci-dessous.
> **Aucun des deux nœuds ne doit démarrer (ni reprendre) avant que
> les DEUX restaurations aient réussi.**

```bash
# 1. Éteindre les DEUX nœuds d'abord (gracieusement ; attendre 'shut off').
virsh -c qemu:///system shutdown fw1
virsh -c qemu:///system shutdown fw2
test "$(virsh -c qemu:///system domstate fw1)" = "shut off" &&
test "$(virsh -c qemu:///system domstate fw2)" = "shut off" &&

# 2. Restaurer le point de paire sur fw1 ET fw2. La chaîne &&
#    s'arrête ici si l'une des restaurations échoue : ne rien
#    démarrer (voir la récupération ci-dessous).
virsh -c qemu:///system snapshot-revert fw1 fw-clean &&
virsh -c qemu:///system snapshot-revert fw2 fw-clean &&

# 3. Redémarrer la paire et vérifier (atteint seulement si les deux
#    restaurations ci-dessus ont réussi).
python3 infra/kvm/golden/golden.py start &&
python3 infra/kvm/golden/golden.py verify
```

Si un test `domstate` échoue seulement parce qu'un arrêt gracieux
est encore en cours, attendre `shut off` et revérifier ; ne pas
passer à l'étape 2 tant que les deux tests ne réussissent pas.

**Si l'une des restaurations échoue — STOP, ne démarrer aucun
nœud.** Ne pas lancer `golden.py start` : à l'arrêt, il démarrerait
les deux nœuds dans des états différents. Récupération :

1. Laisser/garder les deux nœuds **à l'arrêt** (le nœud dont la
   restauration a réussi reste à l'arrêt ; vérifier `domstate`
   sur les deux).
2. Lancer `snapshot-list` sur les deux et lire l'erreur `virsh` en
   échec ; vérifier que le point de contrôle visé existe sur le
   nœud dont la restauration a échoué (noms par nœud : `fw1-clean`
   seulement sur fw1, `fw2-clean` seulement sur fw2 ; `fw-clean`
   sur les deux).
3. Corriger la cause, puis terminer **chaque restauration en
   attente** avant de démarrer l'un ou l'autre nœud : réessayer la
   restauration en échec **et toute restauration sautée par la
   chaîne `&&`** — p. ex. si la restauration de fw1 a échoué,
   celle de fw2 n'a jamais été tentée, même si les deux nœuds
   peuvent indiquer `shut off`. Relancer `snapshot-revert` pour
   les deux nœuds (au minimum la restauration en échec et chaque
   restauration sautée), puis revérifier l'état des deux nœuds
   avant de démarrer la paire. Ne jamais laisser une restauration
   sautée en attente en démarrant l'autre nœud.
4. Si la paire ne peut pas être complétée ainsi (p. ex. point de
   contrôle manquant sur un nœud), laisser les deux nœuds à
   l'arrêt et restaurer la paire par une autre voie vérifiée sur
   les **deux** nœuds — p. ex. restaurer les sauvegardes
   `config.xml` exportées, ou recréer le point de paire depuis le
   même état vérifié sur les deux nœuds. Ne jamais démarrer une
   paire désaccordée. La restauration GUI `pfrestore.py` exige un
   nœud *en marche* : restaurer donc les sauvegardes **un nœud à
   la fois, isolé** : garder l'autre nœud à l'arrêt pendant toute
   l'opération (aucun pair de synchronisation/CARP/XMLRPC ne
   tourne ; `br-sync` n'a aucune interface hôte, donc aucun trafic
   de synchronisation vers un pair éteint), démarrer **seulement**
   le nœud cible avec `virsh -c qemu:///system start fwX` (jamais
   `golden.py start`, qui démarre les deux), attendre que son GUI
   soit joignable, lancer `infra/kvm/provision/pfrestore.py` pour
   ce seul nœud (passer `--ca-file <bundle CA>` si une vérification
   TLS est souhaitée ; sinon le certificat auto-signé du labo est
   accepté sans vérification, avec un avertissement), attendre
   tout redémarrage déclenché et vérifier le nœud, puis
   **éteindre à nouveau le nœud cible et confirmer `shut off`
   avant de toucher l'autre nœud** — ne jamais laisser un nœud
   restauré tourner face à un pair non restauré. Répéter pour le
   second nœud avec sa propre sauvegarde. Seulement lorsque **les
   deux** nœuds sont restaurés et vérifiés et tous deux éteints,
   démarrer la paire ensemble (`golden.py start`, puis `verify`).

### Restaurer un snapshot actif (pris VM en marche)

Les snapshots créés pendant que les VM tournent (sans `--disk-only`)
sont *actifs* (disque et RAM) : une restauration simple ramènerait fw1
en marche immédiatement, avant la restauration de fw2. Le point
`ha-working` et `services-ready` sont **disk-only** (les deux VM étaient
éteintes) : restaurer l'un ou l'autre avec la procédure à l'arrêt ci-dessus. Pour un
point actif, restaurer les deux **en pause** à la place, et ne
reprendre qu'après la réussite des deux restaurations (remplacer
`active-checkpoint` par son nom) :

```bash
virsh -c qemu:///system snapshot-revert --paused fw1 active-checkpoint &&
virsh -c qemu:///system snapshot-revert --paused fw2 active-checkpoint &&
test "$(virsh -c qemu:///system domstate fw1)" = "paused" &&
test "$(virsh -c qemu:///system domstate fw2)" = "paused" &&

# Seulement maintenant, les deux restaurations terminées, reprendre
# la paire et vérifier (ne pas utiliser `golden.py start` sur des
# domaines en pause).
virsh -c qemu:///system resume fw1 &&
virsh -c qemu:///system resume fw2 &&
python3 infra/kvm/golden/golden.py verify
```

Si l'une des restaurations en pause échoue, appliquer la même
règle STOP/récupération : ne reprendre **aucun** des deux nœuds,
garder le nœud restauré avec succès en pause, corriger la cause,
puis terminer **chaque restauration en attente** avant de
reprendre l'un ou l'autre nœud — réessayer la restauration en
échec **et toute restauration sautée par la chaîne `&&`** (p. ex.
si la restauration `--paused` de fw1 a échoué, fw2 n'a jamais été
tentée ; relancer la restauration `--paused` déjà réussie est
sans danger et simplifie la chaîne : relancer les deux), et ne
reprendre la paire que lorsque les deux restaurations ont réussi
et que les deux domaines indiquent `paused`. Si le nœud restauré
avec succès a été **éteint** au lieu d'être laissé en pause,
`virsh resume` ne peut pas le reprendre : relancer d'abord
`snapshot-revert --paused` **à nouveau** pour ce nœud (cela le
ramène au point de contrôle à l'état en pause), et seulement
alors — les deux restaurations réussies et les deux nœuds
`paused` — reprendre la paire.

Alternative par nœud seul (retour volontaire d'un seul nœud, toujours
les deux nœuds) : restaurer `fw1-clean` sur `fw1` **et** `fw2-clean`
sur `fw2`, toujours les deux VM éteintes, puis `golden.py start` —
si l'une des restaurations échoue, s'arrêter et ne démarrer aucun
des deux (voir la récupération ci-dessus). Ne pas mélanger le
snapshot clean d'un nœud avec le snapshot de paire de l'autre.

> Remarque : pour un utilisateur non-root, un `virsh` nu utilise par défaut
> `qemu:///session` et n'affiche aucun domaine système ; les domaines du lab
> sont sur `qemu:///system`, donc toujours passer `-c qemu:///system` (ou
> définir `LIBVIRT_DEFAULT_URI=qemu:///system`).

Règles : snapshot seulement depuis un état connu ; restaurer le point
de paire (`services-ready` — 2.9.2, disk-only 2026-12-17 — avant chaque
run M4 ; `ha-working` est le point de retour 2.7.2) sur les **deux** nœuds — snapshots à l'arrêt avec les deux
nœuds éteints, snapshots actifs avec `--paused` — et ne démarrer/reprendre
aucun nœud avant la réussite des deux restaurations ; un snapshot n'est
pas une sauvegarde — exporter aussi `config.xml` à chaque porte et
consigner son SHA-256 dans le journal de bord. Ces sauvegardes
exportées sont des fichiers **en clair**, **non chiffrés**, conservés
hors du dépôt et ignorés par Git : `golden.py export-configs` les
écrit en mode `0600` dans un répertoire `0700` sous
`~/.local/share/pfsense-ha-lab/backups/<horodatage UTC>/`, et les
helpers de provisionnement écrivent leurs fichiers `configs/` en
mode `0600` sous `~/.local/share/pfsense-ha-lab/`
(`$XDG_DATA_HOME/pfsense-ha-lab/` quand le helper concerné
l’applique).
Ce sont leurs permissions et leur emplacement hors du dépôt qui
les protègent.
