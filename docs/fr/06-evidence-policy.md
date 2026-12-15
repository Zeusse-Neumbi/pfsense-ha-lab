# 06 — Politique de preuve

[English](../en/06-evidence-policy.md)

Les preuves brutes sont la seule garantie de mesurabilité du laboratoire :
chaque chiffre du rapport doit remonter à un run immuable sous
`results/raw/`. Ce document est le contrat ; la CI l'applique.

## Répertoire de run et format du run-id

Un répertoire par exécution d'expérience : `results/raw/<run-id>/`, où le
run-id est

```
YYYYMMDDTHHMMSSZ-e0X-rNN
```

correspondant à `^[0-9]{8}T[0-9]{6}Z-e0[1-8]-r[0-9]{2}$` — horodatage de
début en UTC, l'expérience (`e01`…`e08`, en minuscules dans le run-id,
`E01`…`E08` en majuscules dans les métadonnées) et un numéro de répétition
sur deux chiffres. Exemple : `20261212T120000Z-e03-r01`. Le nom du
répertoire doit égaler le `run_id` de son `metadata.json`, et
`experiment_id` doit correspondre à l'expérience encodée dans le run-id.
L'horodatage du run-id doit être un moment UTC calendaire réel et égaler
`started_utc` (RFC 3339 strict, normalisé en UTC).

`harness/collect_evidence.sh <E0X> <run-id> <artifact> [artifact...]` crée
le répertoire de run et un `metadata.json` valide au regard du schéma, en
copiant les artefacts qui ne sont pas déjà dans le répertoire de run et en
enregistrant pour chacun son SHA-256 et sa taille en octets. Il exige les
variables d'environnement `HYPOTHESIS`, `OPERATOR`, `PFSENSE_VERSION`,
`CONFIG_SHA256_FW1`, `CONFIG_SHA256_FW2` (hexadécimal de 64 caractères) et
`SNAPSHOT` (`NOTES` optionnel, `GIT_COMMIT` surchargeable, sinon `HEAD`),
déduit `started_utc` du run-id, valide les métadonnées avec
`tools/check_evidence.py` et refuse d'écraser un run existant. Un artefact
enregistré sous le nom `metadata.json` est refusé. Les métadonnées prévues
sont validées par rapport aux hash calculés depuis les fichiers sources
avant que le répertoire de run ne soit touché ; un verrou par run
sérialise les collecteurs d'un même run-id, de la planification des
artefacts à la publication et au rollback, de sorte qu'un collecteur qui
perd la course laisse intacts un run publié et ses artefacts ; le run est
ensuite préparé dans un répertoire temporaire unique hors de
`results/raw` mais sur le même système de fichiers et publié par un
renommage atomique (lorsque le répertoire de run contient déjà des
artefacts sur place, les copies externes sont créées exclusivement et
`metadata.json` est conservé dans un fichier temporaire caché jusqu'à
ce que la validation du run réel réussisse, puis lié atomiquement à sa
place — il n'existe jamais avant la validation). Les copies effectuées
par le collecteur — copies préparées, copies réelles dans un répertoire
de run préexistant et fichiers `metadata.json` — sont créées
exclusivement avec des permissions réservées au propriétaire (`0600`),
de sorte que ni l'umask du processus ni une source lisible
n'élargissent l'accès à une capture privée ; le renommage atomique
publie les copies préparées `0600` inchangées. Le collecteur
n'exécute aucune validation du checkout après la publication : cet
examen est laissé à `make check`, de sorte qu'un répertoire invalide
sans rapport dans `results/raw` ne peut pas faire échouer un run valide
déjà publié. La publication est validée en mode présence requise
(`--require-present-artifacts`) avant le point de confirmation : le run
préparé avant le renommage atomique, et le run réel avant que ses
métadonnées ne soient liées à leur place — chaque artefact, captures
comprises, doit être présent sur le disque avec un hash et une taille
en octets correspondants au moment de la publication — une capture
déplacée ou disparue après la validation de sa copie préparée fait
échouer la validation du run réel et le run est annulé, au lieu de
publier un hash dont les octets ont disparu. Dans les deux flux,
`metadata.json` est invisible pour les lecteurs du checkout jusqu'à ce
que la validation réussisse (préparation hors de `results/raw`, ou
fichier temporaire caché suivi du lien atomique), et il n'y a ni
validation ni annulation après le point de confirmation (le renommage ou
le lien), de sorte qu'un run accepté par un lecteur du checkout n'est
jamais retiré par le collecteur. En cas d'échec avant le point de
confirmation, le répertoire temporaire, le fichier temporaire caché des
métadonnées et tout fichier copié par cette invocation dans un
répertoire de run préexistant sont supprimés (les artefacts
préexistants sont préservés) : aucun run partiel ne subsiste et le même
run-id peut être réessayé ; des collecteurs concurrents pour un même
run-id ne peuvent pas écraser le run de l'autre.

## Contrat de métadonnées

Chaque répertoire de run contient un `metadata.json`, validé par rapport à
`results/metadata.schema.json` (JSON Schema draft 2020-12). Champs requis :

| Champ | Signification |
|---|---|
| `run_id` | run-id ci-dessus ; doit égaler le nom du répertoire |
| `experiment_id` | l'un de `E01`…`E08` ; doit correspondre au run-id |
| `hypothesis` | par exemple `H1`, ou `H0-baseline` pour la condition témoin |
| `started_utc` | début du run, date-heure RFC 3339 stricte ; normalisée en UTC, elle doit égaler l'horodatage du run-id |
| `operator` | qui a exécuté l'expérience (non vide) |
| `git_commit` | commit auquel correspondent le harness et la documentation (hexadécimal minuscule, 7 à 40 caractères) |
| `snapshot` | snapshot restauré avant le run (par ex. `ha-working`, non vide) |
| `pfsense_version` | version de pfSense testée (non vide) |
| `config_sha256` | objet avec `fw1` et `fw2`, chacun un SHA-256 hexadécimal de 64 caractères du `config.xml` de ce nœud — des hash uniquement, jamais la configuration |
| `notes` | texte libre ; les corrections référencent ici le run remplacé |
| `artifacts` | tableau non vide (`minItems: 1`) d'objets `{path, sha256}` (entier `bytes` optionnel) : chaque artefact du run avec son SHA-256 ; les chemins sont relatifs au répertoire de run, sans chemin absolu, segment `..` ni doublon |

Des propriétés supplémentaires sont autorisées partout pour la
compatibilité ascendante (tout nouveau champ doit être documenté lors de la
prochaine révision du schéma).

`python3 tools/check_evidence.py` est un validateur autonome, limité à la
bibliothèque standard, pour ce schéma ; il s'exécute dans `make check`.
Le hachage des artefacts lit les fichiers (et les blobs git) en continu
par morceaux de 1 Mio, de sorte que la vérification d'une grosse capture
ne nécessite jamais de la charger entièrement en mémoire. Il
vérifie aussi le SHA-256 (et `bytes`, lorsqu'il est déclaré) de chaque
artefact présent sous le répertoire de run ou suivi par git ; un artefact
illisibile est une erreur, et un artefact suivi par un lien symbolique
(ou un chemin qui se résout hors du répertoire de run, par exemple via
un sous-répertoire lié symboliquement) est rejeté sans lecture de la
cible, de sorte que les métadonnées ne peuvent pas faire lire au
validateur des fichiers hors du magasin de preuves ; un `metadata.json`
suivi par un lien symbolique est rejeté de la même manière. Seules les
captures `.pcap`/`.pcapng` absentes du disque et de git (ignorées par
git) ne sont contrôlées qu'au niveau du
format du hash — un artefact non-capture absent fait échouer la validation.
Cette tolérance pour les captures absentes vaut pour ce contrôle de
checkout autonome/de CI (`make check`), qui valide des preuves commitées
dont les captures restent légitimement sur l'hôte d'origine ; la
validation du run réel à la publication, dans le collecteur, exige au
contraire que chaque artefact soit présent sur le disque (mode présence
requise, ci-dessus), car au moment de la collecte l'opérateur a fourni
les octets. Un magasin vide (seul `results/raw/.gitkeep`) est accepté.

## Règle append-only

- Les runs existants sont immuables : ne modifiez, ne renommez et ne
  supprimez jamais un fichier sous `results/raw/<run-id>/` une fois
  commité. Remplacez un run par un nouveau run-id et référencez l'ancien
  dans `notes`.
- La CI l'applique avec `tools/check_evidence_policy.py` en mode strict
  (`--strict` / `EVIDENCE_REQUIRE_BASE=1`, de sorte qu'une base non nulle
  irrésoluble fait échouer), qui compare `results/raw/` à la base de la PR
  via son merge-base (trois points, `--merge-base`, pour les pull requests)
  ou au commit `main` précédent lors d'un push : toute
  suppression/modification/renommage d'un chemin préexistant fait échouer
  (les copies/renommages sont jugés sur leur destination), et les ajouts ne
  sont autorisés que dans un nouveau répertoire de run comportant un
  `metadata.json` valide au regard du schéma. `results/raw/.gitkeep` peut
  être ajouté ou mis à jour librement.

## Hash des artefacts et captures

- Les journaux texte et `metadata.json` sont commités. Les grosses
  captures (`*.pcap`/`*.pcapng`) sont ignorées par git et restent sur
  l'hôte ; leur SHA-256 (et leur taille en octets) est enregistré dans
  `artifacts` de `metadata.json`, de sorte que le rapport reste vérifiable
  sans alourdir git. `tools/check_hygiene.py` fait échouer si une capture
  ou une image disque est un jour suivie.
- Vérifiez un artefact localement avec `sha256sum <fichier>` par rapport au
  hash enregistré avant de l'analyser.

## Aucune fabrication

- N'écrivez jamais un répertoire de run à la main, ne datez jamais un
  horodatage dans le passé et ne copiez jamais les hash d'un autre run. Si
  un run a échoué, consignez l'échec ; un run échoué est une donnée, un run
  fabriqué est une faute.
- Chaque run ne démarre que depuis le snapshot documenté après la gate
  d'état stable (`harness/check_steady_state.sh`, règle 1 du protocole),
  afin que les runs soient comparables et que les répétitions soient des
  échantillons honnêtes, pas des anecdotes.

## Résumé de l'application en CI

| Vérification | Où | Ce qu'elle garantit |
|---|---|---|
| `tools/check_evidence.py` | `make check`, job CI `hygiene` | chaque run commité respecte le schéma, le run-id et l'expérience |
| `tools/check_evidence_policy.py` | job CI `hygiene` vs base de PR / `before` du push | append-only : l'historique sous `results/raw/` n'est jamais réécrit |
| `tools/check_hygiene.py` | `make check`, job CI `hygiene` | aucun `config.xml`, secret, image disque ou capture suivi |
