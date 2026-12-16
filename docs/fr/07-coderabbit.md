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
  que CodeRabbit lit lors de la revue. La source de configuration du
  tableau de bord doit être épinglée sur la branche `main` de confiance
  (voir Activation), et non sur la branche de la PR.
- Il n'y a délibérément **aucun** job `coderabbit` dans
  `.github/workflows/ci.yml`. Dupliquer l'application par un workflow CLI
  exigerait un secret de clé API que ce dépôt ne possède pas,
  consommerait le même quota de revues par développeur, et risquerait les
  contrôles obligatoires. La CI désigne uniquement les trois contrôles
  requis déterministes — `hygiene`, `python`, `pr-policy` — toujours verts
  et jamais contournés. CodeRabbit est une **porte de revue**, pas de la
  CI requise : son contrôle est un signal consultatif/d'achèvement, pas un
  contexte requis de la protection de branche (la protection en vigueur
  n'exige que les trois contrôles CI et 0 approbation ; l'orchestrateur
  retirera `CodeRabbit` des contextes requis avant fusion s'il y figure
  encore). `make check` reste hors-ligne et limité à la bibliothèque
  standard.
- CodeRabbit est une **porte d'approbation** :
  `reviews.auto_approvals.enabled` vaut `true`, avec
  `approve_on_skipped_review: false`, `allow_author_approval: false` et
  `max_merge_risk: low` — il n'approuve que les PR à faible risque dont
  la revue est passée. `reviews.fail_commit_status` vaut `true`, de
  sorte qu'une revue en erreur fait échouer le contrôle consultatif
  `CodeRabbit` (pas un contrôle CI requis). GitHub n'impose que
  `hygiene`/`python`/`pr-policy`, exige 0 approbation et ne peut pas
  épingler l'identité du réviseur. **Politique du projet :** ne fusionner
  qu'avec `APPROVED` `coderabbitai[bot]` sur la tête courante exacte, CI
  requise verte, fils résolus — ou contournement humain documenté
  (étape 3, Activation).

## État observé (2026-12-15, inspection en lecture seule)

Les PR #28 à #31 ont connu des runs `CodeRabbit` en `queued` (capacité
de revue, et non des échecs CI) — voir Dépannage.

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
| `reviews.fail_commit_status` | `true` | Une revue en erreur fait échouer le contrôle consultatif `CodeRabbit` (porte de revue, pas CI requise) au lieu de se terminer en neutre |
| `reviews.auto_approvals.enabled` | `true` | La revue `APPROVED` du robot est le signal normal de fusion pour les PR à faible risque dont la revue est passée (voir ci-dessous) |
| `reviews.auto_approvals.approve_on_skipped_review` | `false` | Les revues ignorées (brouillon, aucun fichier à relire, quota atteint, pause) n'accordent aucune approbation ; ne jamais mettre à `true` |
| `reviews.auto_approvals.allow_author_approval` | `false` | L'auteur de la PR ne peut pas s'auto-approuver via `@coderabbitai approve` |
| `reviews.auto_approvals.max_merge_risk` | `low` | Seuil d'approbation automatique : seules les PR évaluées à risque de fusion `low` sont auto-approuvées ; un risque supérieur n'est jamais auto-approuvé (corrigez/simplifiez, ou contournement humain documenté) |
| `reviews.auto_review.enabled` | `true` | Revue automatique des PR à l'ouverture |
| `reviews.auto_review.drafts` | `false` | Les brouillons sont ignorés par défaut ; le passage en « prêt » déclenche la première revue |
| `reviews.auto_review.base_branches` | `["^main$"]` | Cible explicite (`main` est aussi la branche par défaut, donc ceci est une ceinture de sécurité) |
| `reviews.auto_review.auto_pause_after_reviewed_commits` | `0` (actuellement configuré) | `0` désactive la pause automatique, donc les pushes ne suspendent pas les revues et chaque push est relu ; un `@coderabbitai pause` manuel reste possible et ne vaut pas approbation |
| `reviews.path_filters` | exclusions uniquement | Images/ISO/captures/`config.xml`/secrets/`__pycache__` exclus ; un motif d'inclusion transformerait la liste en liste blanche et sauterait le code, la doc et la config hors liste |
| `reviews.path_instructions` | 12 entrées | Jumeaux bilingues, preuves append-only, gardes dry-run shell, outils stdlib uniquement, modèles d'infra, conventions GitHub, protocoles d'expérience |
| `reviews.tools` | shellcheck, ruff, yamllint, actionlint, gitleaks | Miroir des linters et portes que ce dépôt utilise réellement |
| `reviews.pre_merge_checks` | non défini | Les règles déterministes de titre/corps/issue (y compris le `status:ready` des issues liées, via `issues: read` au niveau du job) vivent déjà dans le job CI `pr-policy` ; les contrôles personnalisés CodeRabbit relèvent d'un plan payant et ne sont pas activés |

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
3. **Imposé par GitHub vs politique du projet :** la CI se limite à
   `hygiene`, `python`, `pr-policy` (toujours verts, jamais contournés) ;
   la protection de branche n'exige que ces trois contrôles et 0
   approbation, et ne peut pas épingler l'identité du réviseur (un
   mainteneur seul ne peut pas s'auto-approuver). Le contrôle
   `CodeRabbit` est un signal consultatif/d'achèvement de la porte de
   revue, pas un contexte requis CI/protection de branche
   (l'orchestrateur le retirera des contextes requis avant fusion s'il y
   figure encore). **Politique du projet :** ne fusionner qu'avec
   `APPROVED` `coderabbitai[bot]` sur la tête courante exacte, CI requise
   verte, tous les fils résolus — ou contournement documenté ci-dessous.
   **Rounds/constats :** 3 rounds CodeRabbit maximum ; si le round 3
   n'approuve pas, arrêtez, ne poussez rien, escaladez au mainteneur. Les
   constats Critical/Major bloquent (corrigez, ou simplifiez/divisez) ;
   les constats minor/architecture non — ouvrez une issue `review-debt`,
   liez-la dans les réponses aux fils, résolvez les fils.
   **Contournement humain autorisé** (uniquement) : (a) CodeRabbit
   indisponible ou contrôle absent/en file/en attente/en échec, la revue
   ne peut donc pas aboutir, (b) risque supérieur à `low` irréductible
   sans changement de portée déraisonnable, (c) réparation
   d'urgence/rollback, ou (d) limite de 3 rounds atteinte avec seulement
   des constats minor/architecture restants. Procédure (condition a
   incluse — aucune modification de la protection de branche n'est jamais
   faite) : le mainteneur publie un commentaire de contournement nommant
   le SHA exact de la tête + la raison + une issue `review-debt` pour les
   constats non résolus, confirme la CI requise
   (`hygiene`/`python`/`pr-policy`) verte et tous les fils résolus,
   consigne sa signature/approbation sur la PR et fusionne ; consignez le
   contournement dans la PR/l'issue. La signature ne couvre que ce SHA
   exact de tête : si la tête change (amend/push), elle est invalide —
   revérifiez l'éligibilité et renouvelez-la pour la nouvelle tête avant
   fusion. (Une revue ignorée n'accorde aucune approbation ; les erreurs
   ne font échouer que le contrôle consultatif.)
4. Dépenser le quota délibérément : regrouper les commits en un seul
   push, garder les PR en cours en brouillon, et utiliser
   `@coderabbitai pause` / `resume` sur les longues branches (voir les
   [limites de débit](https://docs.coderabbit.ai/management/rate-limits)
   et [quand les revues tournent](https://docs.coderabbit.ai/pr-reviews/when-reviews-run)).

**Source de configuration de confiance (obligatoire) :** dans le tableau
de bord CodeRabbit, régler la source de configuration sur la branche
`main` (branche par défaut) de confiance — et non sur la branche de la
PR — refléter la politique de ce dépôt dans les surcharges globales et
désactiver les changements de configuration depuis les PR de confiance,
afin qu'une PR ne puisse pas relâcher sa propre porte de revue. Ordre
d'amorçage : l'épinglage au tableau de bord et les surcharges globales
viennent d'abord (ce sont eux qui régissent la PR de configuration
elle-même, alors que `main` peut encore porter un fichier ancien) ; le
fichier `.coderabbit.yaml` fusionné sur `main` porte désormais
`auto_approvals.enabled: true`, `approve_on_skipped_review: false`,
`allow_author_approval: false`, `max_merge_risk: low` et
`auto_pause_after_reviewed_commits: 0` — mais le réglage de source au
tableau de bord vit hors de git et ne peut pas être vérifié depuis le
dépôt seul ; confirmez-le donc au tableau de bord (et via
`@coderabbitai configuration`, qui affiche les valeurs résolues
réellement utilisées) avant de vous fier à la porte. Après une demande
de revue, vérifier une revue fraîche `APPROVED` de `coderabbitai[bot]`
sur la tête courante — ou un contournement documenté (étape 3) ; tant
qu'aucun des deux ne tient, ne pas considérer la porte comme satisfaite.

## Vérifier la porte après une demande de revue

Un contrôle `CodeRabbit` vert seul ne vaut pas approbation : les
revues ignorées ou limitées par le quota peuvent réussir le contrôle
consultatif alors que l'approbation est refusée
(`approve_on_skipped_review: false`), et les erreurs de revue ne font
échouer que le contrôle consultatif (`fail_commit_status: true`).
Vérifiez sur le **SHA exact de la tête courante**, comme suit.

1. **Avant de demander** (`@coderabbitai configuration` /
   `@coderabbitai full review`), consignez le SHA de la tête et la
   dernière revue existante du robot, afin de pouvoir prouver ensuite
   la fraîcheur :

   ```bash
   gh pr view <N> --json headRefOid --jq .headRefOid
   gh api --paginate repos/Zeusse-Neumbi/pfsense-ha-lab/pulls/<N>/reviews \
     --jq '.[] | select(.user.login == "coderabbitai[bot]") | {id, state, commit_id, submitted_at}'
   ```

   Utilisez `--paginate` sur chaque endpoint de liste (revues,
   commentaires, check-runs) pour ne manquer aucune page tardive d'une
   longue PR, et exigez la valeur REST `user.login` exactement
   `coderabbitai[bot]` — et non le `author.login` GraphQL
   (`coderabbitai`, sans `[bot]`) affiché par
   `gh pr view --json reviews`, qui n'égale jamais l'identité REST.
2. **Une fois la revue terminée**, relancez la requête paginée des
   revues et exigez une revue *nouvelle* (un `id`/`submitted_at`
   postérieur à l'instantané consigné avant la demande) avec
   `user.login` exactement `coderabbitai[bot]`, `state` exactement
   `APPROVED`, et `commit_id` exactement le SHA de la tête courante.
   Une approbation antérieure à la demande ne compte pas, même pour le
   même SHA : un changement au tableau de bord ou de configuration ne
   change pas le SHA, donc seule une approbation postérieure à la
   demande prouve qu'elle vient de la politique de confiance.
   Recoupez avec le check run sur cette tête (`gh pr checks <N>`, ou
   `repos/Zeusse-Neumbi/pfsense-ha-lab/commits/<SHA>/check-runs`
   paginé, filtré sur le run `CodeRabbit`), inspectez les commentaires
   de revue paginés (`pulls/<N>/reviews/<review-id>/comments`),
   confirmez que tous les fils de conversation sont résolus, et
   confirmez que la CI requise (`hygiene`/`python`/`pr-policy`) est
   verte sur la même tête.
3. **La signature de contournement est épinglée à la tête :** le
   commentaire du mainteneur de l'étape 3 d'Activation ne couvre que
   le SHA qu'il nomme. Si la tête change (amend/push), cette signature
   est invalide — relancez les vérifications ci-dessus sur la nouvelle
   tête, confirmez que la condition de contournement tient toujours,
   et publiez un commentaire renouvelé nommant le nouveau SHA avant de
   fusionner.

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
| Les revues s'arrêtent après quelques pushes | La pause automatique est désactivée (`auto_pause_after_reviewed_commits: 0`) ; un `@coderabbitai pause` manuel est la cause probable | `@coderabbitai resume` ou `@coderabbitai review` |
| Aucun contrôle `CodeRabbit` du tout | Application non installée/activée, webhook perdu, ou permission Checks/statut de commit absente | Le mainteneur revérifie l'installation et les permissions au tableau de bord, puis `@coderabbitai full review` ; si la revue ne peut pas aboutir, contournement documenté (a) (sans modifier la protection de branche) |
| « No files to review » / revue ignorée | Tous les fichiers changés correspondent à `path_filters` (par ex. uniquement images, captures ou `config.xml`) | Attendu pour les PR d'artefacts seuls ; l'hygiène CI interdit toujours de les committer |
| « Review rate limited » / revue ignorée mais contrôle vert | Quota atteint ; le contrôle consultatif peut passer, mais aucune approbation n'est accordée (`approve_on_skipped_review: false`), donc la fusion normale exige encore `APPROVED` CodeRabbit ou un contournement documenté (CI requise inchangée) | Attendre le renouvellement, puis demander une revue manuellement |
| Contrôle en échec après une erreur de revue | La revue a échoué (résumé non publié, délais) ; `fail_commit_status: true` fait échouer le contrôle consultatif `CodeRabbit` (pas la CI requise) | `@coderabbitai full review` rejoue le même commit ; si la revue ne peut pas aboutir, contournement documenté (a) |
| Changement de config apparemment ignoré | La source du tableau de bord est épinglée sur `main` de confiance (par conception), ou une erreur d'analyse est retombée sur les défauts | `@coderabbitai configuration` affiche la config effective ; fusionner les changements de config via `main` |

Lectures complémentaires : [sémantique du contrôle de statut](https://docs.coderabbit.ai/pr-reviews/status-check),
[filtres de fichiers](https://docs.coderabbit.ai/pr-reviews/which-files).
Les règles de preuve, de bilinguisme et de secrets que les instructions
par chemin appliquent sont définies dans `CONTRIBUTING.fr.md`,
`docs/fr/06-evidence-policy.md`, et `tools/check_i18n.py` /
`tools/check_hygiene.py` / `tools/check_evidence.py`.
