# 07 — Revue automatisée CodeRabbit

[English](../en/07-coderabbit.md)

CodeRabbit est un robot réviseur IA qui commente les pull requests. Dans ce
dépôt, il fonctionne **comme application GitHub, et non comme workflow
GitHub Actions** : le contrôle `CodeRabbit` d'une PR est un check run
appartenant à l'application `coderabbitai` (et non `github-actions`), et
aucun fichier de workflow, secret ou jeton de ce dépôt n'intervient dans
sa production. Ce document consigne ce qui est configuré dans
[`.coderabbit.yaml`](../../.coderabbit.yaml) (racine du dépôt), comment
l'activer, et la porte de fusion qu'il impose désormais.

**Politique : ne jamais fusionner sans l'approbation CodeRabbit.** Une PR
ne peut fusionner que lorsque son commit de tête porte une revue
CodeRabbit terminée **et** une véritable revue GitHub `APPROVED` de
`coderabbitai[bot]` (voir « Règle de fusion » ci-dessous). Cette porte
ne s'applique que lorsque les étapes d'activation ci-dessous ont fixé
une source de configuration fiable et vérifié une approbation fraîche
du robot ; jusque-là, elle n'est pas encore active. Un contrôle
`CodeRabbit` vert seul ne vaut pas approbation : le succès du contrôle
signifie seulement qu'une tentative de revue s'est terminée, et ses
constats restent consultatifs tant que la porte d'approbation ci-dessous
ne les transforme pas en blocage.

## Comment il fonctionne ici

- L'application GitHub installée sur `Zeusse-Neumbi/pfsense-ha-lab` publie
  le check run `CodeRabbit` (et, lorsque `review_progress` est activé, sa
  progression) directement sur le commit de tête de chaque PR et — lorsque
  les Automatic Approvals sont activées — soumet son verdict comme une
  véritable revue GitHub. Du côté du dépôt, la seule entrée est le fichier
  `.coderabbit.yaml`, versionné, que CodeRabbit lit lors de la revue ; une
  PR issue d'une branche du même dépôt ouverte par un membre peut être
  relue par rapport au fichier de sa propre branche, mais l'activation
  fiable (voir « Étapes d'activation ») fixe la source de configuration
  à la branche `main`/par défaut fiable et/ou aux remplacements globaux
  du tableau de bord, de sorte qu'une branche de PR ne peut pas
  affaiblir la politique contre laquelle elle est jugée.
- Il n'y a délibérément **aucun** job `coderabbit` dans
  `.github/workflows/ci.yml`. Dupliquer l'application par un workflow CLI
  exigerait un secret de clé API que ce dépôt ne possède pas,
  consommerait le même quota de revues par développeur, et risquerait les
  contrôles obligatoires. Les portes déterministes restent dans la CI, et
  `make check` reste hors-ligne et limité à la bibliothèque standard.
- Le blocage repose sur deux couches, car aucune ne suffit seule :
  - `reviews.fail_commit_status: true` — une revue arrêtée par une erreur
    est signalée comme un contrôle **en échec**, donc les erreurs
    bloquent. Sans cela, une revue en erreur se terminait en neutre et
    passait.
  - `reviews.auto_approvals.enabled: true` (Automatic Approvals,
    fonctionnalité du plan Essentials ou supérieur — « Essentials+ ») — CodeRabbit soumet une
    véritable revue GitHub : `APPROVED` seulement lorsque la revue du
    dernier commit est terminée, que les fils requis sont résolus, que
    les contrôles pré-fusion passent et que les limites de risque
    configurées sont satisfaites ; `REQUEST_CHANGES` en présence de
    constats bloquants. Il ne fusionne jamais rien lui-même.
  - `approve_on_skipped_review: false` — les revues ignorées (brouillon,
    limite de fichiers, …) retiennent l'approbation. Ne jamais passer à
    `true`.
  - `max_merge_risk: low` — une limite de risque configurée exige une
    évaluation du risque de fusion couvrant le commit courant. Une PR dont
    tous les fichiers sont exclus par `path_filters` ne reçoit aucune
    évaluation : l'approbation est donc retenue plutôt que soumise sans
    aucune évaluation de risque.
  - `allow_author_approval: false` — l'auteur de la PR ne peut pas
    approuver sa propre PR avec `@coderabbitai approve`. Ne jamais passer
    à `true`.
  - Les revues ignorées, limitées par le quota, en erreur ou annulées
    retiennent toutes l'approbation. Noter l'asymétrie : une revue limitée
    par le quota ne *fait jamais échouer* le contrôle `CodeRabbit`, donc
    le contrôle peut être vert alors que l'approbation est retenue — c'est
    précisément pour cela que la règle d'approbation requise ci-dessous
    existe.

## Règle de fusion (protection de branche sur `main`)

`main` exige les contrôles `hygiene`, `python`, `pr-policy` et
`CodeRabbit` (strict : la branche doit être à jour), **et** 1 revue
d'approbation avec révocation des approbations périmées à chaque nouveau
push. La protection de branche GitHub ne peut pas imposer l'identité de
l'approbateur — l'approbation de n'importe quelle identité satisfait
cette règle — elle n'impose donc pas à elle seule cette politique. La
procédure de fusion ci-dessous doit vérifier que la revue `APPROVED` sur
le commit de tête courant a été soumise par `coderabbitai[bot]` (si un
règlement (ruleset) ou une règle de code-owner peut imposer l'identité de
l'approbateur requis, l'utiliser aussi, sans s'y fier seul). Ce dépôt a
un seul auteur : en pratique, l'approbation requise est la revue
`APPROVED` de `coderabbitai[bot]` — il n'y a pas d'approbateur humain de
repli.

Le commit de tête d'une PR ne peut fusionner que lorsque **toutes** ces
conditions sont réunies :

1. tous les contrôles requis sont verts, y compris `CodeRabbit` ;
2. le contrôle `CodeRabbit` est `Finished`/succès — et non neutre,
   ignoré, limité par le quota, en pause ou annulé ;
3. `coderabbitai[bot]` a soumis une revue `APPROVED` sur ce commit de
   tête — vérifier via l'endpoint REST des revues
   (`gh api --paginate repos/Zeusse-Neumbi/pfsense-ha-lab/pulls/<N>/reviews`) qu'une
   revue a `user.login` exactement `coderabbitai[bot]`, `state` exactement
   `APPROVED` et `commit_id` exactement le SHA de tête courant avant de
   fusionner ; une approbation d'une autre identité ne compte pas (tout
   nouveau push la révoque et consomme du quota de revue). `--paginate`
   récupère toutes les pages, de sorte que l'approbation du commit de
   tête n'est pas omise sur une PR de plus de 30 revues. Ne comparez pas
   la sortie de `gh pr view --json reviews` : cette requête GraphQL expose
   `author.login` (`coderabbitai`, sans `[bot]`), qui n'est jamais égal au
   `user.login` REST ;
4. tous les fils de conversation de relecture sont résolus ; et
5. la branche est à jour par rapport à `main`, sans contournement
   administrateur.

Si CodeRabbit ne peut pas terminer une revue — en file, limitée par le
quota, en erreur, annulée, en pause ou ignorée — **ne fusionnez pas**.
Attendez le renouvellement de la fenêtre de quota
(`@coderabbitai reviews remaining?`), puis demandez
`@coderabbitai full review` ; traitez les constats, poussez-les en un
seul lot, et relisez la nouvelle approbation avant de fusionner. Ne
contournez jamais une approbation absente en passant
`approve_on_skipped_review` à `true`, en utilisant le raccourci d'auteur
`@coderabbitai approve`, ou par un contournement administrateur. Si le
plan n'offre pas les Automatic Approvals (Essentials+ et un siège sont
requis), les fusions restent bloquées jusqu'à résolution du plan/des
sièges — escaladez au mainteneur ; ne contournez pas.

## État observé (2026-12-15, inspection en lecture seule)

- L'application **est** installée : les PR portent un check run
  `CodeRabbit` de l'application `coderabbitai`, et `coderabbitai[bot]`
  publie des commentaires et des revues.
- La PR #33 a terminé sa revue ; les PR #34 à #37 restaient en `queued`
  (« Review queued ») et la #38 s'est terminée en `cancelled`. Plusieurs
  PR ont été fusionnées sans approbation CodeRabbit avant l'entrée en
  vigueur de cette politique — à l'époque, `CodeRabbit` était seulement
  consultatif (`auto_approvals.enabled: false`,
  `fail_commit_status: false`) et ne figurait pas parmi les contrôles
  requis. C'est la leçon que cette configuration encode désormais : un
  signal CodeRabbit vert ou absent ne doit plus jamais être lu comme
  « relu ».
- Cette formulation désigne la **capacité de revue** (le quota glissant
  par développeur des plans gratuits / par siège), et non la CI de ce
  dépôt : plusieurs PR ont été ouvertes et poussées à quelques minutes
  d'intervalle le même matin, et chaque push consomme une revue. Depuis
  l'intérieur du dépôt, on ne peut pas distinguer avec certitude cette
  cause d'une inscription au tableau de bord incomplète, d'un siège
  manquant ou de permissions d'application absentes — les vérifications
  pour le mainteneur ci-dessous tranchent.

## Résumé de la configuration

Schéma V2 (validé par rapport au
[`schema.v2.json`](https://coderabbit.ai/integrations/schema.v2.json)
officiel ; voir la
[référence de configuration](https://docs.coderabbit.ai/reference/configuration)
et le [guide du fichier de configuration](https://docs.coderabbit.ai/configuration/file)) :

| Réglage | Valeur ici | Raison |
|---|---|---|
| `language` / `tone_instructions` | `en-US`, ton concis citant les règles | Le code, les modèles et les commits sont canoniquement en anglais dans ce dépôt |
| `reviews.profile` | `chill` | Ton de la revue uniquement ; n'affecte pas le blocage (approbation/attente) |
| `reviews.high_level_summary` | `true` (+ instructions) | Le résumé doit signaler les jumeaux bilingues, les runs de preuve, les secrets, l'issue liée |
| `reviews.abort_on_close` | `true` | Arrêter le travail sur une PR fermée ou fusionnée |
| `reviews.review_progress` / `commit_status` | `true` / `true` | Check run `CodeRabbit` visible, repli en statut de commit conservé |
| `reviews.fail_commit_status` | `true` | Une revue en erreur fait échouer le contrôle requis et bloque la fusion (les revues limitées par le quota ne font jamais échouer le contrôle ; l'approbation est retenue à la place) |
| `reviews.auto_approvals.enabled` | `true` | Soumettre une véritable revue GitHub : `APPROVED` seulement sur une revue du dernier commit terminée, fils résolus, contrôles pré-fusion verts et limites de risque satisfaites ; `REQUEST_CHANGES` pour les constats bloquants. Ne fusionne jamais |
| `reviews.auto_approvals.approve_on_skipped_review` | `false` | Les revues ignorées retiennent l'approbation ; ne jamais passer à `true` |
| `reviews.auto_approvals.max_merge_risk` | `low` | Une limite configurée exige une évaluation du risque de fusion du commit courant : une PR composée uniquement de fichiers exclus (aucune évaluation) retient l'approbation au lieu d'approuver sans évaluation |
| `reviews.auto_approvals.allow_author_approval` | `false` | L'auteur de la PR ne peut pas s'auto-approuver avec `@coderabbitai approve` ; l'approbation doit venir d'une revue terminée |
| `reviews.auto_review.enabled` | `true` | Revue automatique des PR à l'ouverture |
| `reviews.auto_review.drafts` | `false` | Les brouillons sont ignorés par défaut ; le passage en « prêt » déclenche la première revue |
| `reviews.auto_review.base_branches` | `["^main$"]` | Cible explicite (`main` est aussi la branche par défaut, donc ceci est une ceinture de sécurité) |
| `reviews.auto_review.auto_pause_after_reviewed_commits` | `0` | Ne met jamais les revues en pause automatiquement (`0` désactive la pause automatique) : chaque push est relu, de sorte que le contrôle `CodeRabbit` requis et son approbation ne sautent jamais sur les pushes ultérieurs. Le plan repose sur la consommation et les revues de PR sont exemptées de la limite de revues incluses, il n'y a donc aucun quota glissant à préserver ici. Un `@coderabbitai pause` manuel reste possible ; une pause n'est **pas** une approbation — aucune approbation n'est soumise pour les pushes non relus ; `@coderabbitai resume` réactive |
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
`docs/en/06-evidence-policy.md` ; `**/*.sh` et `harness/**` exigent le
motif sûr par défaut de `harness/inject_fault.sh` (affichage seul, sauf
`--apply` plus `LAB_CONFIRM=YES`, `set -euo pipefail`, expansions
guillemetées) ; `tools/**/*.py` exige des vérificateurs hors-ligne et
stdlib uniquement, avec tests ; `infra/**` n'autorise que des modèles et
des exemples ; `.github/**` protège les contrôles requis — y compris
`CodeRabbit` et les réglages d'approbation de ce fichier — et les
conventions « Conventional Commits » et liaison d'issue.

## Étapes d'activation (mainteneur / orchestrateur)

Fusionner `.coderabbit.yaml` est nécessaire mais insuffisant — le côté
application et la protection de branche sont hors du dépôt. La règle de
fusion par approbation n'est **pas encore active** : ne l'imposez pas,
et ne fusionnez pas en vous y fiant, avant d'avoir activé une politique
fiable et vérifié une approbation fraîche du robot (étapes 1–2). La
fusion qui place ce fichier sur `main` pour la première fois est
l'étape d'amorçage qui le rend possible.

1. **Activer d'abord une politique fiable (contrôlée par le
   mainteneur).** Dans le tableau de bord CodeRabbit
   ([app.coderabbit.ai](https://app.coderabbit.ai)), vérifier que
   l'organisation existe, que ce dépôt est activé, que l'auteur de la PR
   détient un siège, et que le plan inclut les Automatic Approvals
   (**Essentials+** ; sans cela, aucune revue `APPROVED` du robot n'est
   jamais soumise et les fusions restent bloquées — escaladez, ne
   contournez pas). Vérifier que l'installation de l'application GitHub
   accorde les permissions nécessaires pour publier des check runs ou des
   statuts de commit, commenter les PR et soumettre des revues (Checks ou
   Commit statuses en lecture/écriture, plus Pull requests en
   lecture/écriture). Avant de vous fier à une configuration de branche
   de PR, fixer la source de configuration à la branche `main`/par défaut
   fiable et/ou activer les remplacements globaux du tableau de bord
   reflétant ce fichier (`reviews.auto_approvals.enabled: true`,
   `reviews.fail_commit_status: true`,
   `reviews.auto_approvals.max_merge_risk: low`,
   `reviews.auto_approvals.approve_on_skipped_review: false`,
   `reviews.auto_approvals.allow_author_approval: false`). Lorsque la
   branche par défaut est la source de configuration, laisser aussi
   « Allow configuration changes from trusted PRs » (« autoriser les
   changements de configuration depuis des PR fiables ») **désactivé**
   dans le tableau de bord, afin qu'une PR fiable ne puisse pas modifier
   `.coderabbit.yaml` (par exemple pour retirer la limite de risque de
   fusion) puis être approuvée selon sa propre politique affaiblie. Les
   remplacements globaux sont essentiels tant que `main` porte encore
   l'ancien fichier qui désactive les approbations : une source `main`
   seule lirait alors une politique qui ne peut jamais approuver, et la
   PR de configuration ne pourrait pas obtenir le verdict qu'exige la
   nouvelle règle. Ne vous fiez pas à une source de branche du même
   dépôt seule : elle laisse une PR tester son propre fichier, mais
   laisse aussi les PR suivantes affaiblir la politique contre laquelle
   elles sont jugées.
2. **Vérifier une approbation fraîche avant d'imposer la règle de
   fusion.** Ouvrir ou pousser une PR de test (la PR de configuration
   elle-même peut servir, jugée selon la politique du tableau de bord de
   l'étape 1). Avant de demander la revue, noter le SHA de tête courant
   et la dernière revue existante de `coderabbitai[bot]`
   (`submitted_at`/`id`) via l'endpoint REST paginé des revues
   (`gh api --paginate repos/Zeusse-Neumbi/pfsense-ha-lab/pulls/<N>/reviews`) ;
   la revue demandée est celle soumise **après** ce point. Commenter
   `@coderabbitai configuration` pour afficher la configuration résolue,
   `@coderabbitai full review` pour forcer une revue fraîche, attendre
   la fin de cette revue demandée, puis vérifier via le même endpoint
   paginé qu'une **nouvelle** revue de `coderabbitai[bot]` avec l'état
   `APPROVED` et un `commit_id` égal au SHA de tête courant exact a été
   soumise après la demande (un `id`/`submitted_at` de revue postérieur
   à celui noté auparavant). Une approbation antérieure à la demande de
   revue ne satisfait pas ce contrôle, même si elle porte sur le même
   SHA de tête — changer les réglages du tableau de bord ne change pas
   le SHA, donc une approbation antérieure à la demande ne prouve rien
   quant à la politique fiable. Tant que ce n'est pas vérifié, la porte
   d'approbation n'est pas
   active : ne fusionnez pas en vous y fiant et n'activez pas l'exigence
   d'approbation dans la protection de branche ; corrigez plutôt le
   plan, les sièges, les permissions ou la source — ne contournez jamais
   et n'affaiblissez jamais les réglages pour obtenir une approbation.
3. **Fusionner cette configuration en amorçage, puis imposer la règle.**
   Fusionner cette PR de configuration — l'étape d'amorçage qui place le
   fichier de politique sur `main` ; la politique du tableau de bord de
   l'étape 1 est ce qui lui permet d'obtenir le `APPROVED` vérifié à
   l'étape 2. Après la fusion, confirmer que la source de configuration
   est la branche `main`/par défaut fiable (en gardant les remplacements
   globaux de l'étape 1 comme garde-fou), et revérifier comme à l'étape 2
   sur une PR de test fraîche que `coderabbitai[bot]` approuve (`APPROVED`)
   la tête courante sous la configuration sourcée depuis `main`. Ce n'est
   qu'ensuite que, dans la protection de branche GitHub de `main`, exiger
   les contrôles `hygiene`, `python`, `pr-policy` et `CodeRabbit` avec des
   branches strictement à jour, exiger 1 revue d'approbation avec
   révocation des approbations périmées à chaque nouveau push, exiger la
   résolution des conversations, et appliquer les règles aux
   administrateurs aussi (pas de contournement administrateur). La
   protection de branche ne peut pas imposer l'identité de l'approbateur
   (l'approbation de quiconque la satisfait) : la procédure de fusion doit
   donc vérifier en plus — via l'endpoint REST paginé des revues
   ci-dessus, en comparant `user.login` (`coderabbitai[bot]`), `state`
   (`APPROVED`) et `commit_id` (le SHA de tête courant) — qu'une telle
   approbation existe sur le SHA de tête courant juste avant la fusion
   (`gh pr view --json reviews` rapporte le `author.login` GraphQL,
   `coderabbitai`, non comparable) ; utiliser aussi, si disponible, un
   règlement (ruleset) ou une règle de code-owner imposant l'identité de
   l'approbateur. Ce dépôt ayant un seul auteur, l'approbateur effectif
   est `coderabbitai[bot]`. À partir de là, la règle est préservée : une
   modification de `.coderabbit.yaml` sur une branche de PR seule ne peut
   pas affaiblir la politique fiable contre laquelle elle est jugée.
4. Dépenser le quota délibérément : regrouper les commits en un seul
   push, garder les PR en cours en brouillon, et utiliser
   `@coderabbitai pause` / `resume` sur les longues branches (voir les
   [limites de débit](https://docs.coderabbit.ai/management/rate-limits)
   et [quand les revues tournent](https://docs.coderabbit.ai/pr-reviews/when-reviews-run)).
   Chaque push révoque l'approbation précédente et consomme du quota ;
   relisez donc l'approbation sur le commit de tête juste avant la fusion.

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
disponibles, et inspecter l'état réel de la PR, des contrôles et de la
protection en lecture seule avec `gh` :

```bash
python3 -c 'import yaml; yaml.safe_load(open(".coderabbit.yaml"))'   # syntaxe
coderabbit config validate                                             # si la CLI est installée
mkdir -p /tmp/opencode && curl -fsSL https://coderabbit.ai/integrations/schema.v2.json -o /tmp/opencode/schema.v2.json
python3 -c 'import json,yaml,jsonschema; jsonschema.validate(yaml.safe_load(open(".coderabbit.yaml")), json.load(open("/tmp/opencode/schema.v2.json")))'
gh pr checks <N>                                                       # états des contrôles sur le commit de tête
gh pr view <N> --json headRefOid --jq .headRefOid                      # SHA de tête courant
gh api --paginate repos/Zeusse-Neumbi/pfsense-ha-lab/pulls/<N>/reviews --jq '.[] | select(.user.login == "coderabbitai[bot]" and .state == "APPROVED") | .commit_id'  # commit_id APPROVED du robot : doit inclure le SHA de tête (user.login REST ; pas author.login de gh pr view)
gh api repos/Zeusse-Neumbi/pfsense-ha-lab/branches/main/protection     # contrôles requis + approbations
```

## Dépannage

| Symptôme | Cause probable | Action |
|---|---|---|
| Contrôle bloqué en `queued` / « Review queued » | Quota épuisé ou capacité indisponible (limite glissante par développeur) ; plusieurs PR/pushes en peu de temps | `@coderabbitai reviews remaining?`, attendre le renouvellement de la fenêtre, regrouper les pushes ; vérifier sièges/plan au tableau de bord. Ne fusionnez pas : aucune approbation n'existe |
| Aucune revue sur une PR brouillon | `auto_review.drafts: false` (par conception) | Passer la PR en « prêt », ou commenter `@coderabbitai review` |
| La revue s'arrête après quelques pushes | Pas la pause automatique : `auto_pause_after_reviewed_commits: 0` la désactive, les revues ne se mettent donc jamais en pause automatiquement après un certain nombre de commits. Un `@coderabbitai pause` manuel, un quota épuisé ou une revue ignorée en est la cause. Une pause n'est pas une approbation | `@coderabbitai resume` ; le nouveau push est alors relu et l'approbation relue sur le commit de tête |
| Aucun contrôle `CodeRabbit` du tout | Application non installée/activée, webhook perdu, ou permission Checks/statut de commit absente | Le mainteneur revérifie l'installation et les permissions au tableau de bord, puis `@coderabbitai full review` |
| « No files to review » / revue ignorée | Tous les fichiers changés correspondent à `path_filters` (par ex. uniquement images, captures ou `config.xml`), ou la revue a été ignorée autrement | Attendu pour les PR d'artefacts seuls ; l'hygiène CI interdit toujours de les committer. Avec `approve_on_skipped_review: false`, aucune approbation n'est soumise pour une revue ignorée, et avec `max_merge_risk: low` l'approbation est retenue pour une PR composée uniquement de fichiers exclus, faute d'évaluation du risque de fusion — ne fusionnez pas une telle PR dans `main` sans revue terminée et évaluée |
| « Review rate limited » mais contrôle vert | Quota atteint ; les revues limitées ne font jamais échouer le contrôle, mais l'approbation est retenue | Ne fusionnez pas sur le contrôle vert. Attendre le renouvellement de la fenêtre, puis `@coderabbitai full review` |
| Contrôle en échec / erreur | La revue a échoué (résumé non publié, délais) ; avec `fail_commit_status: true`, le contrôle requis échoue | `@coderabbitai full review` rejoue le même commit ; traitez les constats, poussez en un seul lot, relisez l'approbation |
| `REQUEST_CHANGES` ou aucune revue `APPROVED` | Constats bloquants, fils non résolus, ou commit de tête non relu/périmé | Traitez les constats et les fils, poussez en un seul lot, et relisez la nouvelle approbation sur le nouveau commit de tête. Chaque push révoque l'ancienne approbation |
| Les revues se terminent mais n'approuvent jamais | Le plan n'offre pas les Automatic Approvals (Essentials+ requis), un remplacement du tableau de bord les désactive, ou les limites de risque ne sont pas satisfaites | Le mainteneur corrige plan/sièges/config source du tableau de bord ; ne contournez pas et n'activez pas `approve_on_skipped_review` |
| Changement de config apparemment ignoré | Les remplacements globaux/config source du tableau de bord remplacent le fichier du dépôt, ou erreur d'analyse silencieusement retombée sur les défauts | `@coderabbitai configuration` affiche la config effective ; chercher un avertissement d'analyse dans le résumé de la PR |

Lectures complémentaires : [sémantique du contrôle de statut](https://docs.coderabbit.ai/pr-reviews/status-check),
[automatic approvals](https://docs.coderabbit.ai/pr-reviews/automatic-approvals),
[filtres de fichiers](https://docs.coderabbit.ai/pr-reviews/which-files).
Les règles de preuve, de bilinguisme et de secrets que les instructions
par chemin appliquent sont définies dans `CONTRIBUTING.fr.md`,
`docs/fr/06-evidence-policy.md`, et `tools/check_i18n.py` /
`tools/check_hygiene.py` / `tools/check_evidence.py`.
