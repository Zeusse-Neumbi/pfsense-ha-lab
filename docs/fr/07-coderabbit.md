# 07 — Revue automatisée CodeRabbit

[English](../en/07-coderabbit.md)

CodeRabbit est un robot réviseur IA qui commente les pull requests. Dans ce
dépôt, il fonctionne **comme application GitHub, et non comme workflow
GitHub Actions** : le contrôle `CodeRabbit` d'une PR est un check run
appartenant à l'application `coderabbitai` (et non `github-actions`), et
aucun fichier de workflow, secret ou jeton de ce dépôt n'intervient dans
sa production. Ce document consigne ce qui est configuré dans
[`.coderabbit.yaml`](../../.coderabbit.yaml) (racine du dépôt), comment
l'activer, et ce que signifie réellement son état `pending` sur les PR
récentes.

## Comment il fonctionne ici

- L'application GitHub installée sur `Zeusse-Neumbi/pfsense-ha-lab` publie
  le check run `CodeRabbit` (et, lorsque `review_progress` est activé, sa
  progression) directement sur le commit de tête de chaque PR. Du côté du
  dépôt, la seule entrée est le fichier `.coderabbit.yaml`, versionné,
  que CodeRabbit lit lors de la revue ; une PR issue d'une branche du même
  dépôt ouverte par un membre utilise le fichier de sa propre branche, de
  sorte que ce fichier est testé par la PR qui le modifie.
- Il n'y a délibérément **aucun** job `coderabbit` dans
  `.github/workflows/ci.yml`. Dupliquer l'application par un workflow CLI
  exigerait un secret de clé API que ce dépôt ne possède pas,
  consommerait le même quota de revues par développeur, et risquerait les
  contrôles obligatoires. Les portes déterministes restent dans la CI :
  `hygiene`, `python` et `pr-policy` sont les contrôles requis sur `main`
  (protection de branche, vérifiée en lecture seule), et `make check`
  reste hors-ligne et limité à la bibliothèque standard.
- CodeRabbit est **consultatif**. `reviews.auto_approvals.enabled` vaut
  `false` (la clé actuelle du schéma ; `reviews.request_changes_workflow`
  n'en est que l'ancien alias déprécié), de sorte qu'il n'approuve ni ne
  demande formellement de changements, et `reviews.fail_commit_status`
  vaut `false`, de sorte qu'une revue en erreur se termine en neutre au
  lieu de faire échouer le contrôle.

## État observé (2026-12-15, inspection en lecture seule)

- L'application **est** installée : les PR #28 à #31 portent chacune un
  check run `CodeRabbit` de l'application `coderabbitai`, et
  `coderabbitai[bot]` a publié des commentaires (par ex. les runs Verify
  sur #29 à #31). La fusion n'en a jamais été bloquée, car `CodeRabbit`
  ne figure pas parmi les contextes requis (`hygiene`, `python`,
  `pr-policy`).
- Le contrôle restait en `queued` / « Review queued » avec le résumé
  « CodeRabbit has received this pull request and queued it for review.
  It will start automatically as soon as capacity opens. » Sur #29, il
  s'est finalement terminé en `cancelled`. Cette formulation désigne la
  **capacité de revue** (le quota glissant par développeur des plans
  gratuits / par siège), et non la CI de ce dépôt : plusieurs PR ont été
  ouvertes et poussées à quelques minutes d'intervalle le même matin, et
  chaque push consomme une revue. Depuis l'intérieur du dépôt, on ne peut
  pas distinguer avec certitude cette cause d'une inscription au tableau
  de bord incomplète, d'un siège manquant ou de permissions d'application
  absentes — les vérifications pour le mainteneur ci-dessous tranchent.

## Résumé de la configuration

Schéma V2 (validé par rapport au
[`schema.v2.json`](https://www.coderabbit.ai/integrations/schema.v2.json)
officiel ; voir la
[référence de configuration](https://docs.coderabbit.ai/reference/configuration)
et le [guide du fichier de configuration](https://docs.coderabbit.ai/configuration/file)) :

| Réglage | Valeur ici | Raison |
|---|---|---|
| `language` / `tone_instructions` | `en-US`, ton concis citant les règles | Le code, les modèles et les commits sont canoniquement en anglais dans ce dépôt |
| `reviews.profile` | `chill` | Retour équilibré, sans le bruit du profil `assertive` |
| `reviews.high_level_summary` | `true` (+ instructions) | Le résumé doit signaler les jumeaux bilingues, les runs de preuve, les secrets, l'issue liée |
| `reviews.abort_on_close` | `true` | Arrêter le travail sur une PR fermée ou fusionnée |
| `reviews.review_progress` / `commit_status` | `true` / `true` | Check run `CodeRabbit` visible, repli en statut de commit conservé |
| `reviews.fail_commit_status` | `false` | Une erreur CodeRabbit ne doit jamais bloquer la fusion (voir la politique des contrôles requis) |
| `reviews.auto_review.enabled` | `true` | Revue automatique des PR à l'ouverture |
| `reviews.auto_review.drafts` | `false` | Les brouillons sont ignorés par défaut ; le passage en « prêt » déclenche la première revue |
| `reviews.auto_review.base_branches` | `["^main$"]` | Cible explicite (`main` est aussi la branche par défaut, donc ceci est une ceinture de sécurité) |
| `reviews.auto_review.auto_pause_after_reviewed_commits` | `2` | Préserve le quota horaire sur les branches d'agents à pushes fréquents ; `@coderabbitai resume` réactive |
| `reviews.path_filters` | exclusions uniquement | Images/ISO/captures/`config.xml`/secrets/`__pycache__` exclus ; un motif d'inclusion transformerait la liste en liste blanche et sauterait le code, la doc et la config hors liste |
| `reviews.path_instructions` | 12 entrées | Jumeaux bilingues, preuves append-only, gardes dry-run shell, outils stdlib uniquement, modèles d'infra, conventions GitHub, protocoles d'expérience |
| `reviews.tools` | shellcheck, ruff, yamllint, actionlint, gitleaks | Miroir des linters et portes que ce dépôt utilise réellement |
| `reviews.pre_merge_checks` | non défini | Les règles déterministes de titre/corps/issue vivent déjà dans le job CI `pr-policy` ; les contrôles personnalisés CodeRabbit relèvent d'un plan payant et ne sont pas activés |

Détail des instructions par chemin, en bref : `**/*.en.md`, `**/*.fr.md`,
`docs/en/**`, `docs/fr/**` et `README.md` (racine) signalent un jumeau
absent ou périmé (la règle
`tools/check_i18n.py`) ; `results/raw/**` signale toute modification d'un
run existant et vérifie le contrat `metadata.json` par rapport à
`results/metadata.schema.json` et à
`docs/fr/06-evidence-policy.md` ; `**/*.sh` et `harness/**` exigent le
motif sûr par défaut de `harness/inject_fault.sh` (affichage seul, sauf
`--apply` plus `LAB_CONFIRM=YES`, `set -euo pipefail`, expansions
guillemetées) ; `tools/**/*.py` exige des vérificateurs hors-ligne et
stdlib uniquement, avec tests ; `infra/**` n'autorise que des modèles et
des exemples ; `.github/**` protège les contrôles requis et les
conventions « Conventional Commits » et liaison d'issue.

## Étapes d'activation (mainteneur / orchestrateur)

Fusionner `.coderabbit.yaml` est nécessaire mais insuffisant — le côté
application est hors du dépôt :

1. Dans le tableau de bord CodeRabbit
   ([app.coderabbit.ai](https://app.coderabbit.ai)), vérifier que
   l'organisation existe, que ce dépôt est activé, que l'auteur de la PR
   détient un siège (ou que le quota gratuit est visé), et que
   l'installation de l'application GitHub accorde les permissions
   nécessaires pour publier des check runs ou des statuts de commit et
   commenter les PR (Checks ou Commit statuses en lecture/écriture, plus
   Pull requests en lecture/écriture).
2. Fusionner cette configuration par une PR normale, puis ouvrir (ou
   pousser sur) une PR et suivre le contrôle `CodeRabbit`. Commenter
   `@coderabbitai configuration` sur la PR pour afficher la configuration
   résolue réellement utilisée, et `@coderabbitai full review` pour
   forcer une revue fraîche.
3. **Politique des contrôles requis :** garder `CodeRabbit` *hors* des
   contrôles requis tant que plusieurs revues consécutives ne se sont
   pas terminées avec succès. Une revue en file bloquerait sinon la
   fusion indéfiniment (exactement l'état vu sur #28 à #31). Même
   ensuite, noter la sémantique : les revues ignorées, mises en pause ou
   limitées *passent* un contrôle requis, et avec
   `fail_commit_status: false` les erreurs passent aussi — un contrôle
   `CodeRabbit` requis garantit « une tentative de revue s'est
   terminée », et non « une revue a eu lieu ». Si le mainteneur souhaite
   la garantie forte, le suivi est `fail_commit_status: true` plus des
   approbations humaines requises, décidé et appliqué dans les réglages
   de protection de branche GitHub, pas ici.
4. Dépenser le quota délibérément : regrouper les commits en un seul
   push, garder les PR en cours en brouillon, et utiliser
   `@coderabbitai pause` / `resume` sur les longues branches (voir les
   [limites de débit](https://docs.coderabbit.ai/management/rate-limits)
   et [quand les revues tournent](https://docs.coderabbit.ai/pr-reviews/when-reviews-run)).

## Alternative locale (optionnelle, hors CI)

La [CLI CodeRabbit](https://docs.coderabbit.ai/cli/agent-mode) peut
relire les changements locaux avant l'ouverture d'une PR
(`coderabbit review --agent`) et valider ce fichier
(`coderabbit config validate`). Elle exige une connexion navigateur ou,
en mode headless, une clé API — c'est pourquoi elle n'est **pas** branchée
aux GitHub Actions ici : le dépôt n'a pas ce secret, et l'application
GitHub relit déjà chaque PR. `make check` ne valide pas non plus
`.coderabbit.yaml` intentionnellement : les outils sous `tools/` sont
limités à la bibliothèque standard et PyYAML n'est pas garanti sur le
runner CI. Valider le fichier localement avec l'un des moyens
disponibles :

```bash
python3 -c 'import yaml; yaml.safe_load(open(".coderabbit.yaml"))'   # syntaxe
coderabbit config validate                                             # si la CLI est installée
curl -fsSL https://www.coderabbit.ai/integrations/schema.v2.json -o /tmp/schema.v2.json
python3 -c 'import json,yaml,jsonschema; jsonschema.validate(yaml.safe_load(open(".coderabbit.yaml")), json.load(open("/tmp/schema.v2.json")))'
```

## Dépannage

| Symptôme | Cause probable | Action |
|---|---|---|
| Contrôle bloqué en `queued` / « Review queued » | Quota épuisé ou capacité indisponible (limite glissante par développeur) ; plusieurs PR/pushes en peu de temps | `@coderabbitai reviews remaining?`, attendre le renouvellement de la fenêtre, regrouper les pushes ; vérifier sièges/plan au tableau de bord |
| Aucune revue sur une PR brouillon | `auto_review.drafts: false` (par conception) | Passer la PR en « prêt », ou commenter `@coderabbitai review` |
| La revue s'arrête après quelques pushes | `auto_pause_after_reviewed_commits: 2` a mis les revues automatiques en pause | `@coderabbitai resume` (remet le compteur à zéro) ou `@coderabbitai review` |
| Aucun contrôle `CodeRabbit` du tout | Application non installée/activée, webhook perdu, ou permission Checks/statut de commit absente | Le mainteneur revérifie l'installation et les permissions au tableau de bord, puis `@coderabbitai full review` |
| « No files to review » / revue ignorée | Tous les fichiers changés correspondent à `path_filters` (par ex. uniquement images, captures ou `config.xml`) | Attendu pour les PR d'artefacts seuls ; l'hygiène CI interdit toujours de les committer |
| « Review rate limited » mais contrôle vert | Quota atteint ; le contrôle passe par conception pour ne jamais bloquer la fusion | Attendre, puis demander une revue manuellement |
| Contrôle en échec / erreur neutre | La revue a échoué (résumé non publié, délais) | `@coderabbitai full review` rejoue le même commit ; avec `fail_commit_status: false`, elle ne bloque jamais la fusion |
| Changement de config apparemment ignoré | Règles de branche source de la PR, ou erreur d'analyse silencieusement retombée sur les défauts | `@coderabbitai configuration` affiche la config effective ; chercher un avertissement d'analyse dans le résumé de la PR |

Lectures complémentaires : [sémantique du contrôle de statut](https://docs.coderabbit.ai/pr-reviews/status-check),
[filtres de fichiers](https://docs.coderabbit.ai/pr-reviews/which-files).
Les règles de preuve, de bilinguisme et de secrets que les instructions
par chemin appliquent sont définies dans `CONTRIBUTING.fr.md`,
`docs/fr/06-evidence-policy.md`, et `tools/check_i18n.py` /
`tools/check_hygiene.py` / `tools/check_evidence.py`.
