# results/ — magasin de preuves (append-only)

[English](README.en.md)

- `raw/<run-id>/` — un dossier par exécution d'expérience (ou run de la
  porte d'infrastructure M2), créé par
  `harness/collect_evidence.sh <E0X|M2> <run-id>`. Les runs M2 utilisent un
  run-id `-m2-rNN` et `experiment_id` `M2`, sous les mêmes règles de
  métadonnées et d'append-only. Contenu : `metadata.json`
  (run_id, experiment_id, started_utc, git_commit, config_sha256, snapshot,
  versions), journaux ping/iperf/SSH, dumps d'état, captures d'écran, pcap.
- **Ne jamais éditer ni supprimer un dossier de run.** Une correction est
  un nouvel run-id qui référence l'ancien dans le champ `notes` de ses
  métadonnées.
- Les grosses captures (`*.pcap`) sont ignorées par Git par défaut ;
  les conserver localement avec le même nommage et consigner leur SHA-256
  dans `metadata.json` pour que le rapport reste vérifiable. Les journaux
  texte et les métadonnées sont commités.
- Les scripts d'analyse lisent ici et écrivent figures/tableaux dans
  `../report/`.
