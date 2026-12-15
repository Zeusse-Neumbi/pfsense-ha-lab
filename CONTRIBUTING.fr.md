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
  `experiment`.
- Le titre de la pull request suit le même format conventionnel, lie l'issue
  (`Closes #N` pour la fermer à la fusion, ou `Refs #N`) et contient les
  sections `## Summary` et `## Verification` (voir
  `.github/PULL_REQUEST_TEMPLATE.md`). Le job CI `pr-policy` le vérifie.
- Référencez aussi l'issue dans le corps du commit, par exemple
  `Refs #3 #4 #5`, afin que l'historique reste compréhensible sans ouvrir
  la PR.
- Préservez le quota de revues CodeRabbit : regroupez les commits en un
  seul push, gardez les PR en cours en brouillon jusqu'à ce qu'elles
  soient prêtes, et ne poussez pas de correctifs spéculatifs un commit à
  la fois. Chaque push révoque une approbation CodeRabbit et consomme une
  revue.

## `main` protégée

`main` est protégée et accessible uniquement par pull request.
**Ne fusionnez jamais sans l'approbation CodeRabbit** (voir
`docs/fr/07-coderabbit.md`) :

- historique linéaire (rebase ou squash-merge ; pas de merge commits),
- les vérifications requises doivent réussir (`hygiene`, `python`,
  `pr-policy`, `CodeRabbit`), avec une branche strictement à jour,
- une revue `APPROVED` de `coderabbitai[bot]` doit être présente sur le
  commit de tête (1 revue d'approbation requise ; les approbations
  périmées sont révoquées à chaque nouveau push), ainsi qu'un contrôle
  `CodeRabbit` `Finished`/réussi,
- toutes les conversations de relecture doivent être résolues avant la
  fusion,
- les force-pushes et la suppression de la branche sont interdits pour
  `main`, et il n'y a pas de contournement administrateur.

Si CodeRabbit ne peut pas relire (en file, limité par le quota, en
erreur, annulé, en pause ou ignoré), la PR reste ouverte : attendez le
renouvellement de la fenêtre de quota, demandez
`@coderabbitai full review`, traitez les constats éventuels en un seul
push groupé, et relisez l'approbation sur le nouveau commit de tête avant
de fusionner. Ne passez jamais `approve_on_skipped_review` à `true` et
n'utilisez jamais le raccourci d'auteur `@coderabbitai approve` pour
contourner une approbation absente.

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

- Les sauvegardes `config.xml`, `vault.yml`, `.env` / `*.env.local`, les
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
Debian/Ubuntu) et `ruff` 0.12.0 (la version épinglée par la CI ;
`make check-python` échoue sans lui). Installez Ruff dans un environnement
isolé afin qu'il soit sur le `PATH` pour `make check` — un
`pip install ruff==0.12.0` système échoue sur les environnements gérés
externement tels qu'Ubuntu 24.04 :

```bash
pipx install --spec 'ruff==0.12.0' ruff
# ou, avec un environnement virtuel qui reste sur le PATH pour les contrôles :
python3 -m venv ~/.venvs/ruff-0.12.0
~/.venvs/ruff-0.12.0/bin/pip install ruff==0.12.0
export PATH="$HOME/.venvs/ruff-0.12.0/bin:$PATH"
```

La CI installe les deux outils elle-même. Lancez les cibles individuelles
(`make check-i18n`,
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
