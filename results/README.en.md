# results/ — evidence store (append-only)

[Français](README.fr.md)

- `raw/<run-id>/` — one folder per experiment execution, created by
  `harness/collect_evidence.sh <E0X> <run-id>`. Contents: `metadata.json`
  (run_id, experiment_id, started_utc, git_commit, config_sha256, snapshot,
  versions), ping/iperf/SSH logs, state dumps, screenshots, pcaps.
- **Never edit or delete a run folder.** A correction is a new run-id that
  references the old one in its metadata `notes`.
- Large captures (`*.pcap`) are git-ignored by default; keep them locally
  with the same naming, and record their SHA-256 in `metadata.json` so the
  report remains verifiable. Text logs and metadata are committed.
- Analysis scripts read from here and write figures/tables to `../report/`.
