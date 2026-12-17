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
`harness/collect_evidence.sh <E0X|M2> <run-id> <artifact> [artifact...]`
publie un run *nouveau* (voir ci-dessous) et refuse tout run existant.

### Preuves de la porte d'infrastructure M2

Les runs M2 consignent les preuves de la porte d'infrastructure (vérification
du NAT de l'hôte et de la connectivité cloud), et non une répétition
d'expérience. Ils suivent le même contrat de répertoire, de métadonnées, de
hash et d'append-only, avec un run-id `-m2-rNN` (`m2` en minuscules dans le
run-id, compteur toujours sur deux chiffres) et `experiment_id` `M2`, par
exemple `20261215T090000Z-m2-r01` ; le motif du run-id accepte `e0[1-8]` ou
`m2`. Les rapports doivent présenter ces runs comme des preuves de porte
d'infrastructure, jamais comme des résultats d'expérience E01…E08.

## Contrat de métadonnées

Chaque répertoire de run contient un `metadata.json`, validé par rapport à
`results/metadata.schema.json` (JSON Schema draft 2020-12). Champs requis :

| Champ | Signification |
|---|---|
| `run_id` | run-id ci-dessus ; doit égaler le nom du répertoire |
| `experiment_id` | l'un de `E01`…`E08`, ou `M2` pour une preuve de porte d'infrastructure ; doit correspondre au run-id |
| `hypothesis` | par exemple `H1`, ou `H0-baseline` pour la condition témoin |
| `started_utc` | début du run, date-heure RFC 3339 en UTC |
| `operator` | qui a exécuté l'expérience |
| `git_commit` | commit auquel correspondent le harness et la documentation |
| `snapshot` | snapshot restauré avant le run (par ex. `services-ready`) |
| `pfsense_version` | version de pfSense testée |
| `config_sha256` | objet avec `fw1` et `fw2`, chacun un SHA-256 hexadécimal de 64 caractères du `config.xml` de ce nœud — des hash uniquement, jamais la configuration |
| `notes` | texte libre ; les corrections référencent ici le run remplacé |
| `artifacts` | tableau d'objets `{path, sha256}` (entier `bytes` optionnel) : chaque artefact du run avec son SHA-256 |

Des champs optionnels propres à l'expérience sont ajoutés par le collecteur
depuis des variables d'environnement non vides : `fault` (`FAULT=`, cellule
E05 : `lan-down`, `wan-down`, `sync-down`) et `carp_profile` (`CARP_PROFILE=`,
profil E08 : `A`, `B`, `C`).

Des propriétés supplémentaires sont autorisées partout pour la
compatibilité ascendante (tout nouveau champ doit être documenté lors de la
prochaine révision du schéma).

`python3 tools/check_evidence.py` est un validateur autonome, limité à la
bibliothèque standard, pour ce schéma ; il s'exécute dans `make check`. Un
magasin vide (seul `results/raw/.gitkeep`) est accepté.

Le collecteur exige `HYPOTHESIS`, `OPERATOR`, `PFSENSE_VERSION`,
`CONFIG_SHA256_FW1`/`FW2` et `SNAPSHOT` dans l'environnement (`NOTES`
optionnel, `GIT_COMMIT` sinon `HEAD`), déduit `started_utc` du run-id et
hache les artefacts fournis par nom de base. Il les copie dans un répertoire
de staging privé (`0700`, fichiers `0600`) sur le même système de fichiers,
valide les métadonnées stagées en mode require-present — chaque artefact
présent avec SHA-256 et taille concordants, captures incluses — puis publie
par renommage atomique exclusif (sans écrasement) vers
`results/raw/<run-id>`. Une destination existante
(fichier, répertoire ou lien symbolique) est refusée avant et lors de la
publication ; en cas d'échec, le staging est supprimé sans run partiel, et le
run-id peut être réessayé.

## Règle append-only

- Les runs existants sont immuables : ne modifiez, ne renommez et ne
  supprimez jamais un fichier sous `results/raw/<run-id>/` une fois
  commité. Remplacez un run par un nouveau run-id et référencez l'ancien
  dans `notes`.
- La CI l'applique avec `tools/check_evidence_policy.py`, qui compare
  `results/raw/` à la base de la PR (ou au commit `main` précédent lors
  d'un push) : toute suppression/modification/renommage d'un chemin
  préexistant fait échouer, et les ajouts ne sont autorisés que dans un
  nouveau répertoire de run comportant un `metadata.json` valide au regard
  du schéma. Les ajouts/mises à jour de `.gitkeep` sont ignorés ; la CI
  exécute `--strict` (`EVIDENCE_REQUIRE_BASE=1`) : PR en merge-base (trois
  points), push en deux points, base introuvable = échec (pas d'ignoré).

## Hash des artefacts et captures

- Les journaux texte et `metadata.json` sont commités. Les grosses
  captures (`*.pcap`/`*.pcapng`) sont ignorées par git et restent sur
  l'hôte ; leur SHA-256 (et leur taille en octets) est enregistré dans
  `artifacts` de `metadata.json`, de sorte que le rapport reste vérifiable
  sans alourdir git. `tools/check_hygiene.py` fait échouer si une capture
  ou une image disque est un jour suivie.
- Vérifiez un artefact localement avec `sha256sum <fichier>` par rapport au
  hash enregistré avant de l'analyser.
- `tools/check_evidence.py` vérifie aussi que chaque artefact déclaré est
  présent et lisible dans son répertoire de run et vérifie son SHA-256/sa
  taille en streaming (chunks de 1 Mio, sur disque ou comme blob git) ;
  un artefact absent échoue sauf si son chemin se termine par
  `.pcap`/`.pcapng` (insensible à la casse). Les chemins d'artefact
  absolus ou avec `..`, les artefacts, `metadata.json` ou répertoires de
  run symlinkés et les chemins résolus hors du répertoire de run sont
  rejetés avec des erreurs génériques non divulgantes. Les décalages de
  `started_utc` doivent être de la forme `±HH:MM`, heures 00–23 et
  minutes 00–59.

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

Cette politique ne couvre que les preuves de runs. Les preuves de la
porte de revue pour les fusions (`APPROVED` frais de `coderabbitai[bot]`
sur le SHA exact de la tête, vérifié comme dans
`docs/fr/07-coderabbit.md`) sont définies dans le doc 07, pas ici.
