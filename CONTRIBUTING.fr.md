# Contribuer

[English](CONTRIBUTING.en.md)

Ce dépôt est un laboratoire de recherche bilingue (EN/FR). Les règles
ci-dessous garantissent des changements relisibles, des preuves
reproductibles et l'absence de secrets dans git. Elles sont appliquées par
`make check` et par la CI sur chaque pull request.

## Développement piloté par les issues

- Tout changement commence par une issue GitHub : choisissez le formulaire
  adapté (rapport de bug, chore ou expérience) et remplissez-le entièrement
  avant d'écrire du code. Les expériences sont protocolées dans l'issue —
  l'hypothèse d'abord, les résultats ensuite.
- Travaillez sur une branche créée depuis `main`, nommée selon le travail :
  `feat/<nom-court>`, `fix/<nom-court>`, `docs/<nom-court>`,
  `chore/<nom-court>`, ou `experiment/E0X-<nom-court>` pour les expériences.
- Ouvrez une pull request vers `main` lorsque le travail est prêt. Les
  pushes directs sur `main` sont interdits (voir « `main` protégée »).

## Commits et pull requests

- Utilisez les [Conventional
  Commits](https://www.conventionalcommits.org/) :
  `<type>(<scope>): <résumé>`, par exemple `fix(harness): quote tap path in
  inject_fault.sh` ou `chore(ci): enforce PR workflow`. Types acceptés :
  `feat`, `fix`, `docs`, `chore`, `test`, `refactor`, `ci`, `build`,
  `experiment`, `perf`, `style`, `revert`.
- Le titre de la pull request suit le même format conventionnel, lie l'issue
  (`Closes #N` pour la fermer à la fusion, ou `Refs #N`) et contient les
  sections `## Summary` et `## Verification` (voir
  `.github/PULL_REQUEST_TEMPLATE.md`). Le job CI `pr-policy` le vérifie.
- Chaque issue liée (`Closes #N`/`Refs #N`) doit porter le label exact
  `status:ready`. N'ajoutez ce label qu'après validation de la checklist
  de complétude de l'issue (périmètre explicite à un seul sujet, critères
  d'acceptation testables, diff prévu ≤500 lignes, dépendances/ordre
  consignés, commandes de vérification listées). Le job CI `pr-policy`
  l'applique (`tools/check_issue_ready.py`, `issues: read` au niveau du
  job) et échoue fermé si une issue ne peut pas être récupérée.
- Référencez aussi l'issue dans le corps du commit, par exemple
  `Refs #3 #4 #5`, afin que l'historique reste compréhensible sans ouvrir
  la PR.
- Limitez chaque pull request à **un seul sujet / une seule issue
  feuille**. Plafond strict : **500 lignes modifiées** (ajouts +
  suppressions, tous fichiers, binaires inclus), cible **≤300**
  lignes. Au-delà, divisez ou empilez la pull request. Le job CI
  `pr-policy` applique ce plafond (`tools/check_pr_size.py`) ;
  CodeRabbit peut approuver automatiquement les pull requests à faible
  risque qui passent la revue.

## Politique de revue (CodeRabbit)

- Gardez les PR petites, à sujet unique et à faible risque : cible
  ≤200–300 lignes modifiées, plafond strict 500 (appliqué par la CI),
  pas de refactorisations mélangées ; un seul push par cycle de revue.
- Au maximum **3 rounds CodeRabbit** par PR. Si le round 3 n'approuve
  pas (ou demande encore des changements / ne peut pas aboutir),
  arrêtez, ne poussez plus rien et escaladez au mainteneur.
- Les constats **Critical/Major** bloquent la fusion : corrigez-les, ou
  simplifiez/divisez la PR. Les constats **Minor/architecture** ne
  bloquent pas : ouvrez une issue `review-debt`
  (`.github/ISSUE_TEMPLATE/review_debt.yml`), liez-la dans les réponses
  aux fils, résolvez les fils et ne les poursuivez pas dans la PR.
- Fusion normale : `APPROVED` CodeRabbit sur la tête courante exacte, CI
  requise verte, tous les fils résolus. La CI ne comprend que les trois
  contrôles requis déterministes `hygiene`, `python`, `pr-policy`
  (toujours verts, jamais contournés) ; CodeRabbit est une porte de
  revue, pas un contrôle CI/protection de branche requis.
- Contournement humain autorisé uniquement pour : (a) CodeRabbit
  indisponible ou contrôle absent/en file/en attente/en échec (la revue
  ne peut pas aboutir), (b) risque supérieur à `low` irréductible sans
  changement de portée déraisonnable, (c) réparation d'urgence/rollback,
  ou (d) limite de 3 rounds atteinte avec seulement des constats
  minor/architecture restants. Procédure : commentaire du mainteneur sur
  la PR nommant le SHA exact de la tête + la raison + une issue
  `review-debt` pour les constats non résolus, CI requise
  (`hygiene`/`python`/`pr-policy`) verte (ne jamais la contourner), fils
  résolus, signature consignée sur la PR (protection de branche : seuls
  les trois contrôles CI et 0 approbation requis ; un mainteneur seul ne
  peut pas s'auto-approuver, le commentaire/la fusion vaut signature) ;
  consignez le contournement dans la PR/l'issue. Ceci s'applique sans
  modifier la protection de branche. La signature ne couvre que ce SHA
  exact — si la tête change (amend/push), elle est invalide et doit être
  renouvelée pour la nouvelle tête. Voir `docs/fr/07-coderabbit.md`.
- Après une demande de revue, vérifiez la porte sur le SHA exact de la
  tête avant de fusionner : les revues REST paginées
  (`gh api --paginate repos/<owner>/<repo>/pulls/<N>/reviews`) montrent
  une revue fraîche `coderabbitai[bot]` `APPROVED` dont le `commit_id`
  est la tête courante (exigez le `user.login` REST, pas le
  `author.login` GraphQL), le check run `CodeRabbit` sur cette tête est
  terminé, la CI requise est verte et les fils sont résolus. Un
  contrôle vert seul ne vaut pas approbation : les revues ignorées ou
  limitées par le quota la refusent, et les erreurs ne font échouer que
  le contrôle consultatif. La source de configuration du tableau de
  bord doit rester épinglée sur la branche `main` de confiance
  (vérifiez la configuration résolue via `@coderabbitai configuration`),
  afin qu'une PR ne puisse pas relâcher sa propre porte. Commandes
  complètes : `docs/fr/07-coderabbit.md` (« Vérifier la porte »).

## `main` protégée

`main` est protégée et accessible uniquement par pull request :

- historique linéaire (rebase ou squash-merge ; pas de merge commits),
- les vérifications requises doivent réussir (`hygiene`, `python`,
  `pr-policy`),
- toutes les conversations de relecture doivent être résolues avant la
  fusion,
- les force-pushes et la suppression de la branche sont interdits pour
  `main`.

## Règles de preuve (append-only)

Les preuves brutes vivent dans `results/raw/<run-id>/` et sont en
**append-only** :

- Ne modifiez, ne renommez et ne supprimez jamais un run existant. Une
  correction est un nouveau run-id dont les `notes` référencent le run
  remplacé.
- Chaque répertoire de run contient un `metadata.json` validé par rapport
  à `results/metadata.schema.json` (voir `docs/en/06-evidence-policy.md`) :
  run-id, expérience, hypothèse, heure de début UTC, opérateur, commit git,
  snapshot, version de pfSense, hash SHA-256 des configurations (jamais les
  configurations elles-mêmes) et une liste `artifacts` avec le SHA-256 de
  chaque artefact.
- Les grosses captures (`*.pcap`/`*.pcapng`) sont ignorées par git ; elles
  restent sur l'hôte et seuls leurs hash sont commités, dans
  `metadata.json`.
- **N'inventez jamais de résultats.** Si un run n'a pas eu lieu, il n'y a
  pas de répertoire de run. Consignez ce qui s'est réellement passé, y
  compris les échecs.
- La CI applique l'append-only avec `tools/check_evidence_policy.py` ; le
  `make check` hors ligne valide chaque run commité avec
  `tools/check_evidence.py`.

## Règles sur les secrets

Ne commitez jamais de secrets ni d'état sensible du laboratoire :

- Les sauvegardes `config.xml`/`*-config.xml`/`*-base.xml` (modèles de domaine KVM exceptés), `vault.yml`/`vault.yaml`, `.env`/`.env.*`/`*.env.local`, les
  clés privées, les tokens et les journaux contenant des identifiants sont
  interdits dans git (`tools/check_hygiene.py` fait échouer la CI si un
  fichier suivi correspond).
- N'enregistrez que les hash SHA-256 des configurations, jamais les
  configurations elles-mêmes.
- Si un secret est commité par accident, faites-le pivoter et réécrivez
  l'historique avec le mainteneur plutôt que de committer silencieusement
  un « correctif ».

## Règle bilingue

Chaque fichier humain `.en.md` a son jumeau `.fr.md` (et inversement), au
même chemin ou selon la paire documentée (`README.md`/`README.fr.md`,
`CONTRIBUTING.en.md`/`CONTRIBUTING.fr.md`). `make check-i18n` l'applique
en CI. Le code, les messages de commit, les clés JSON et les gabarits
GitHub restent en anglais uniquement (canonique).

## Exécuter les vérifications

```bash
make check   # appairage i18n, XML, hygiène, preuves, scripts, python
```

`make check` est entièrement hors ligne (aucun téléchargement, aucune VM).
Il requiert `shellcheck` (`sudo apt install shellcheck` sur
Debian/Ubuntu) et, pour la parité avec la CI, `ruff` 0.12.0 dans un
environnement isolé — `make check-python` ignore ruff localement avec un
avertissement lorsqu'il est absent, alors que la CI l'exécute toujours :

```bash
pipx install 'ruff==0.12.0'   # binaire en venv isolé ; assurez-vous que ~/.local/bin est dans le PATH (pipx ensurepath)
```

Vous pouvez aussi utiliser un venv dédié conservé dans le `PATH`
(`python3 -m venv ~/.venvs/ruff-0.12.0`, y installer `ruff==0.12.0`, puis
exporter son répertoire `bin/`) — un simple `pip install ruff` système
échoue sur les environnements gérés externement (par ex. Ubuntu 24.04)
et peut diverger de la version épinglée. La CI installe actuellement
ruff sans version épinglée ; l'épinglage CI à 0.12.0 est suivi
séparément (#43), les versions locale et CI peuvent donc différer
jusqu'à sa fusion. Lancez les cibles individuelles (`make check-i18n`,
`make check-xml`, `make check-hygiene`, `make check-evidence`,
`make check-scripts`, `make check-python`) pour isoler un échec, et
`python3 -m unittest discover -s tools/tests -v` pour la suite de tests
des vérifications Python.

## Ajouter une expérience

1. Ouvrez une issue avec le formulaire d'expérience : hypothèse (et base
   H0), variables indépendantes/dépendantes, chemin du protocole,
   répétitions et critères de réussite/échec, chemin des preuves et
   éventuelle gate de build.
2. Rédigez ou mettez à jour le protocole dans
   `experiments/E0X/README.en.md` **et** `README.fr.md` sur la branche
   `experiment/E0X-<nom-court>` ; faites-le relire et fusionner avant de
   lancer quoi que ce soit.
3. Au moment du run, restaurez le snapshot documenté, confirmez l'état
   stable, puis collectez les preuves dans un nouveau
   `results/raw/<run-id>/` (voir `harness/collect_evidence.sh` et
   `docs/en/06-evidence-policy.md`).
4. Commitez uniquement le nouveau répertoire de run (métadonnées +
   journaux texte), référencez l'issue depuis la PR, et rapportez la
   médiane/l'IQR sur toutes les répétitions — jamais un run anecdotique
   isolé.
