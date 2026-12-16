# infra/kvm/golden — État doré M1 (démarrage, vérification, export, snapshots)

[English](README.en.md)

`golden.py` conduit les domaines libvirt FW1/FW2 déjà définis
(`virsh -c qemu:///system`) à travers la séquence d'état doré M1
(issue #10) :

```text
start -> verify -> export-configs -> snapshot
```

Il capture l'**état de configuration de base vérifié par nœud** déjà
appliqué sur les disques FW1/FW2 sous forme de snapshots dorés, et
exporte des sauvegardes privées `config.xml` dont seuls les SHA-256
doivent aller dans le journal de bord. Il ne crée ni ponts, ni shims,
ni disques, ni domaines, n'utilise jamais `sudo`, et n'écrit jamais
de `config.xml` dans le dépôt Git.

## Prérequis

- Réseau hôte persistant M1 appliqué (#9) : les ponts `br-cloud`,
  `br-lan`, `br-sync` et les shims macvlan `cloud-shim`
  (10.10.10.1/24, segment passerelle WAN) et `lan-shim`
  (10.10.20.2/24, segment LAN) existent. Voir `../host-bridges.sh`
  et son README ; `golden.py` les *vérifie* seulement et échoue avec
  un message actionnable s'ils manquent.
- Les domaines FW1/FW2 sont définis sur `qemu:///system` avec leurs
  disques installés (`virtio`, slots bus-0), comme dans
  `../domain-fw1.xml` / `../domain-fw2.xml`. Les configurations de
  base par nœud sont déjà appliquées sur disque : FW1 = WAN
  10.10.10.11/24, LAN 10.10.20.252/24, SYNC 172.16.20.1/30 ; FW2 =
  WAN 10.10.10.12/24, LAN 10.10.20.253/24, SYNC 172.16.20.2/30.
  L'ordre des NIC est identique sur les deux domaines : WAN
  (`br-cloud`), LAN (`br-lan`), SYNC (`br-sync`).
- Python 3.10+ accessible via `python3`. Deux paquets tiers sont
  importés paresseusement, seulement là où ils servent : `requests`
  pour `export-configs` et `paramiko` pour la partie SSH de
  `verify` (installer par ex.
  `sudo apt install python3-requests python3-paramiko` ou
  `python3 -m pip install --user requests paramiko`). Tout le reste
  est la bibliothèque standard.

## Variables d'environnement (aucun secret dans Git, aucun sur la ligne de commande)

| Variable | Signification |
|---|---|
| `PFSENSE_USER` | Utilisateur GUI/SSH (défaut : `admin`) |
| `PFSENSE_PASSWORD` | Mot de passe GUI/SSH. Requis pour `export-configs` ; `verify` n'exécute ses contrôles SSH que s'il est défini. Ne jamais le passer en argument CLI (historique shell / liste des processus), ne jamais le committer. Jusqu'à son changement, c'est le mot de passe par défaut de l'installateur. |
| `PFSENSE_HA_ALLOW_BACKUP_IN_REPO=1` | Dérogation exceptionnelle autorisant `export-configs` à écrire dans un arbre de travail Git. Désactivée par défaut ; voir « Emplacement des sauvegardes » ci-dessous. |
| `REQUESTS_CA_BUNDLE` / `CURL_CA_BUNDLE` | Fichier/répertoire de bundle CA vérifiant le TLS des GUI sans `--ca-file` (`--ca-file` prime ; un bundle invalide est une erreur, jamais ignoré silencieusement). Sans l'un ni l'autre, le TLS des GUI n'est pas vérifié et un avertissement bruyant est affiché. |

```bash
export PFSENSE_PASSWORD='…'   # depuis votre coffre de secrets, pas depuis Git
```

## Séquence d'exécution

Depuis la racine du dépôt :

```bash
python3 infra/kvm/golden/golden.py start            # vérifie les liens, démarre les VM, attend les GUI (~180 s)
python3 infra/kvm/golden/golden.py verify           # contrôles stricts, résumé PASS/FAIL
python3 infra/kvm/golden/golden.py export-configs   # sauvegardes privées config.xml + SHA-256
python3 infra/kvm/golden/golden.py snapshot         # arrêt gracieux, snapshots dorés, VM laissées éteintes
```

### `start`

Vérifie que `br-cloud`, `br-lan`, `br-sync`, `cloud-shim` et
`lan-shim` existent (échoue en listant les manquants et en renvoyant
à #9 / `host-bridges.sh`), démarre `fw1`/`fw2` avec
`virsh -c qemu:///system start` s'ils sont éteints (les VM déjà en
marche sont laissées telles quelles), puis attend jusqu'à
`--timeout` secondes (défaut 180) que `https://10.10.20.252/` et
`https://10.10.20.253/` répondent HTTP 200 (TLS vérifié seulement avec `--ca-file` ou un `REQUESTS_CA_BUNDLE`/`CURL_CA_BUNDLE` valide — les GUI du lab utilisent des certificats auto-signés ; sinon non vérifié, avec avertissement bruyant). C'est la seule
sous-commande qui change l'état d'alimentation des VM, hors l'arrêt
dans `snapshot`.

### `verify`

Lecture seule. Affiche une ligne `[PASS]`/`[FAIL]`/`[SKIP]` par
contrôle et un résumé final ; code de sortie non nul dès qu'un
contrôle échoue :

- les deux domaines sont `running` (`virsh domstate`) ;
- les sources NIC de `virsh domiflist` sont exactement
  `br-cloud`, `br-lan`, `br-sync` dans cet ordre (WAN/LAN/SYNC) ;
- les deux GUI répondent HTTP 200 ;
- `ping` atteint 10.10.20.252 et 10.10.20.253 ;
- si `PFSENSE_PASSWORD` est défini : SSH (paramiko ; clés hôtes vérifiées contre `~/.ssh/known_hosts` par défaut — l'amorcer avec `ssh-keyscan`/une connexion OpenSSH, ou passer `verify --auto-add-host-key` pour un TOFU explicite au premier contact) vers les deux nœuds, avec
  vérification de `vtnet0` = 10.10.10.11/.12, `vtnet1` =
  10.10.20.252/.253, `vtnet2` = 172.16.20.1/.2 et du hostname
  `fw1`/`fw2` (un FQDN de type `fw1.lab.local` est accepté). Sans
  mot de passe, ces deux contrôles sont `[SKIP]` et le résultat est
  *partiel*.

### `export-configs`

Se connecte aux deux GUI (gestion `__csrf_magic` sur `/index.php`,
puis l'action « Download configuration as XML » sur
`/diag_backup.php` — même flux que l'ancien script de session
`pfdownload.py`), puis vérifie que chaque téléchargement se parse
en XML `<pfsense>` et consigne son SHA-256. Les deux configurations
sont téléchargées et validées **avant** toute écriture : un échec
sur FW2 ne laisse donc aucune sauvegarde à moitié.

Emplacement des sauvegardes et politique de secrets :

- Par défaut : `~/.local/share/pfsense-ha-lab/backups/<horodatage UTC>/`
  (ex. `20261215T123456Z/`), créé en mode `0700` ; chaque fichier
  est `0600`. `--backup-dir PATH` remplace le répertoire.
- L'écriture dans un arbre de travail Git est **refusée par
  défaut** (contrôle avant toute connexion), même avec
  `--backup-dir` ; définir `PFSENSE_HA_ALLOW_BACKUP_IN_REPO=1`
  seulement en connaissance de cause. Les sauvegardes `config.xml`
  ne doivent jamais être committées (voir `.gitignore`).
- Contenu : `fw1-config.xml`, `fw2-config.xml`, `SHA256SUMS` et
  `manifest.json` (date UTC, URL source par nœud, nom de fichier,
  taille, SHA-256, hostname lu dans la configuration). **Seuls les
  hashes de `SHA256SUMS` appartiennent au journal de bord** — ne
  jamais y coller un `config.xml` ni le mot de passe.

### `snapshot`

Idempotent. Crée, conformément à
`docs/fr/runbooks/snapshot-restore.md` :

| Snapshot | Domaines | Signification ici |
|---|---|---|
| `fw1-clean` | fw1 | Configuration de base vérifiée du nœud FW1 |
| `fw2-clean` | fw2 | Configuration de base vérifiée du nœud FW2 |
| `fw-clean` | fw1 **et** fw2 | Point de contrôle de la paire : ordre NIC identique, IP uniques par nœud |

Ils capturent l'état de configuration de base vérifié **déjà
appliqué sur disque**. Ce ne sont *pas* des captures d'installation
fraîche — cet état ne peut pas être recréé sans réinstaller, car les
configurations de base ont déjà été restaurées sur les disques.
Lancer d'abord `export-configs` pour que les SHA-256 correspondants
des `config.xml` soient consignés.

Comportement déterministe : si tous les snapshots dorés existent
déjà, rien ne se passe (aucun arrêt). Sinon, `golden.py` arrête
gracieusement les VM en marche (`virsh shutdown`, avec attente —
jamais `destroy`), crée les snapshots disque manquants avec
`virsh -c qemu:///system snapshot-create-as`, liste les snapshots,
et **laisse les VM éteintes**. Relancer `start` quand on en a
besoin. Un snapshot n'est pas une sauvegarde : conserver aussi les
copies exportées de `config.xml`.

Retour à un point de contrôle doré :

```bash
virsh -c qemu:///system snapshot-list fw1
virsh -c qemu:///system snapshot-revert fw1 fw-clean   # et la même chose sur fw2
python3 infra/kvm/golden/golden.py start
```

### `status`

Résumé informatif, lecture seule : liens hôte, état des domaines,
ponts NIC, noms de snapshots, joignabilité des GUI. Contrairement à
`verify`, il n'échoue pas sur des VM éteintes.

## Sorties attendues pour le journal de bord

Consigner, à chaque porte : la ligne de résumé de `verify`
(`verify: … PASS …`), les deux lignes SHA-256 imprimées par
`export-configs` (plus le chemin du répertoire de sauvegarde et
l'horodatage de son `manifest.json`), et la sortie de
`snapshot-list` des deux domaines produite par `snapshot`. Forme
attendue (hashes abrégés) :

```text
verify: 10 PASS, 0 FAIL, 0 SKIP (10 checks)
verify: PASS
fw1-config.xml sha256=<64 caractères hexadécimaux>
fw2-config.xml sha256=<64 caractères hexadécimaux>
export-configs: OK, backup directory ~/.local/share/pfsense-ha-lab/backups/20261215T123456Z/ (mode 0700)
  fw1-clean, fw-clean   (snapshot-list fw1)
  fw2-clean, fw-clean   (snapshot-list fw2)
```

## Ce qui est et n'est pas automatisé

Automatisé : vérification d'*existence* des ponts/shims,
démarrage/arrêt des VM pour le snapshot, vérification
GUI/ping/NIC/SSH, téléchargement + hachage des `config.xml`,
création des snapshots dorés.

Non automatisé (autres issues / étapes manuelles) : création ou
persistance des ponts, shims et règles NAT hôte (#9) ; définition
des domaines et création des disques ; installation pfSense ;
restauration d'un `config.xml` dans un invité ; toute configuration
HA (CARP, pfsync, synchronisation XMLRPC) — jalons ultérieurs.

## Dépannage

| Symptôme | Cause probable / correctif |
|---|---|
| `start` : « required host bridges/shims are missing » | Réseau hôte persistant (#9) pas encore appliqué ; voir Prérequis. |
| Délai dépassé en attente des GUI dans `start` | Invité encore en démarrage (réessayer), segment LAN coupé (`lan-shim`/`br-lan`, routes hôte), ou erreur sur la console invité (`virsh -c qemu:///system console fw1`). |
| `verify` FAIL sur les ponts NIC | L'ordre/sources NIC du domaine a dérivé des `domain-fw*.xml` ; corriger la définition du domaine — l'ordre est contractuel pour la synchronisation XMLRPC ultérieure. |
| Contrôles SSH `[SKIP]` | `PFSENSE_PASSWORD` non défini dans ce shell ; l'exporter pour les activer. |
| Échec d'authentification SSH | Mauvais `PFSENSE_USER`/`PFSENSE_PASSWORD`, ou SSH non activé dans la configuration de base de l'invité. |
| Échec de vérification de la clé hôte SSH | Clé hôte absente de `~/.ssh/known_hosts` (RejectPolicy par défaut) ; l'amorcer (`ssh-keyscan <IP LAN>`) ou utiliser `verify --auto-add-host-key` pour un TOFU explicite. |
| Erreur de bundle CA / avertissement TLS | `--ca-file`/`REQUESTS_CA_BUNDLE` pointe vers un bundle absent/illisible (corriger ou dédéfinir), ou aucun des deux n'est défini et le TLS des GUI n'est pas vérifié (avertissement bruyant). |
| `paramiko`/`requests` absent | Installer selon les Prérequis ; `start`/`status` (et `verify` sans mot de passe) fonctionnent sans eux. |
| « refusing to write … inside a git working tree » | Le répertoire de sauvegarde est dans le dépôt ; utiliser l'emplacement par défaut ou un chemin hors dépôt (voir la dérogation ci-dessus). |
