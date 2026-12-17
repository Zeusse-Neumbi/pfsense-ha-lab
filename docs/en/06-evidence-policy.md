# 06 — Evidence policy

[Français](../fr/06-evidence-policy.md)

Raw evidence is the lab's only claim to measurability: every number in the
report must trace back to an immutable run under `results/raw/`. This
document is the contract; CI enforces it.

## Run directory and run-id format

One directory per experiment execution:
`results/raw/<run-id>/`, where the run-id is

```
YYYYMMDDTHHMMSSZ-e0X-rNN
```

matched by `^[0-9]{8}T[0-9]{6}Z-e0[1-8]-r[0-9]{2}$` — UTC start timestamp, the
experiment (`e01`…`e08`, lowercase in the run-id, uppercase `E01`…`E08` in
metadata), and a two-digit repetition number. Example:
`20261212T120000Z-e03-r01`. The directory name must equal the `run_id` inside
its `metadata.json`, and `experiment_id` must match the experiment encoded in
the run-id. `harness/collect_evidence.sh <E0X|M2> <run-id> <artifact> [artifact...]`
publishes one *new* run (see below) and refuses any existing run.

### M2 infrastructure gate evidence

M2 runs record infrastructure gate evidence (host NAT and cloud connectivity
verification), not an experiment repetition. They use the same directory,
metadata, hashing and append-only contract with a `-m2-rNN` run-id (`m2`
lowercase in the run-id, counter still two digits) and `experiment_id` `M2`,
e.g. `20261215T090000Z-m2-r01`; the run-id pattern accepts `e0[1-8]` or `m2`.
Reports must present these runs as infrastructure gate evidence, never as
E01…E08 experiment results.

## Metadata contract

Every run directory contains `metadata.json`, validated against
`results/metadata.schema.json` (JSON Schema draft 2020-12). Required fields:

| Field | Meaning |
|---|---|
| `run_id` | run-id above; must equal the directory name |
| `experiment_id` | one of `E01`…`E08`, or `M2` for infrastructure gate evidence; must match the run-id |
| `hypothesis` | e.g. `H1`, or `H0-baseline` for the control condition |
| `started_utc` | run start, RFC 3339 date-time in UTC |
| `operator` | who ran the experiment |
| `git_commit` | commit the harness/docs correspond to |
| `snapshot` | VM snapshot restored before the run (e.g. `services-ready`) |
| `pfsense_version` | pfSense version under test |
| `config_sha256` | object with `fw1` and `fw2`, each a 64-hex SHA-256 of that node's `config.xml` — hashes only, never the config |
| `notes` | free text; corrections reference the superseded run here |
| `artifacts` | array of `{path, sha256}` objects (optional `bytes` integer): every artefact of the run with its SHA-256 |

Optional experiment-scoped fields are set by the collector from environment
variables when non-empty: `fault` (`FAULT=`, E05 cell: `lan-down`, `wan-down`,
`sync-down`) and `carp_profile` (`CARP_PROFILE=`, E08 profile: `A`, `B`, `C`).

Additional properties are allowed everywhere for forward compatibility (new
fields must still be documented when the schema is next revised).

`python3 tools/check_evidence.py` is a self-contained, stdlib-only validator
for this schema and runs as part of `make check`. An empty store (only
`results/raw/.gitkeep`) passes.

The collector requires `HYPOTHESIS`, `OPERATOR`, `PFSENSE_VERSION`,
`CONFIG_SHA256_FW1`/`FW2`, and `SNAPSHOT` in the environment (`NOTES` optional,
`GIT_COMMIT` otherwise `HEAD`), derives `started_utc` from the run-id, and
hashes the given artifacts by basename. It copies them into a private staging
directory (`0700`, files `0600`) on the same filesystem, validates the staged
metadata require-present — every artifact present with matching SHA-256 and
size, captures included — and only then publishes by atomic exclusive
(no-replace) rename to
`results/raw/<run-id>`. An existing destination (file, directory, or symlink)
is refused before and at publication; on any failure the staging directory is
removed and no partial run appears, so the run-id can be retried.

## Append-only rule

- Existing runs are immutable: never edit, rename, or delete any file under
  `results/raw/<run-id>/` once committed. Supersede a run with a new run-id
  and reference the old one in `notes`.
- CI enforces this with `tools/check_evidence_policy.py`, which diffs
  `results/raw/` against the PR base (or the previous `main` commit on
  push): any deletion/modification/rename of a pre-existing path fails, and
  additions are allowed only inside a new run directory that includes a
  schema-valid `metadata.json`. `.gitkeep` additions/updates are ignored;
  CI runs `--strict` (`EVIDENCE_REQUIRE_BASE=1`): PRs use merge-base
  (three-dot), pushes two-dot, and an unresolvable base fails closed.

## Artifact hashing and captures

- Text logs and `metadata.json` are committed. Large captures
  (`*.pcap`/`*.pcapng`) are gitignored and stay on the host; their SHA-256
  (and byte size) is recorded in `metadata.json` `artifacts`, so the report
  stays verifiable without bloating git. `tools/check_hygiene.py` fails if
  a capture or disk image is ever tracked.
- Verify an artefact locally with `sha256sum <file>` against the recorded
  hash before analysing it.
- `tools/check_evidence.py` also checks every declared artifact is present
  and readable under its run directory and verifies its SHA-256/size by
  streaming (1 MiB chunks, on disk or as a git blob); an absent artifact
  fails unless its path ends in `.pcap`/`.pcapng` (case-insensitive).
  Absolute/`..` artifact paths, symlinked artifacts, `metadata.json` or
  run directories, and paths resolving outside the run directory are
  rejected with generic, non-disclosing errors. `started_utc` offsets
  must be `±HH:MM` with hours 00–23 and minutes 00–59.

## No fabrication

- Never hand-write a run directory, back-date a timestamp, or copy hashes
  from another run. If a run failed, record the failure; a failed run is
  data, a fabricated one is misconduct.
- Each run starts only from the documented snapshot after the steady-state
  gate (`harness/check_steady_state.sh`, protocol rule 1), so runs are
  comparable and repetitions are honest samples, not anecdotes.

## CI enforcement summary

| Check | Where | What it guarantees |
|---|---|---|
| `tools/check_evidence.py` | `make check`, CI `hygiene` job | every committed run matches the schema, run-id, and experiment |
| `tools/check_evidence_policy.py` | CI `hygiene` job vs PR base / push `before` | append-only: history under `results/raw/` is never rewritten |
| `tools/check_hygiene.py` | `make check`, CI `hygiene` job | no `config.xml`, secrets, disk images, or captures tracked |

This policy covers run evidence only. Review-gate evidence for merges
(fresh `coderabbitai[bot]` `APPROVED` on the exact head SHA, verified as
in `docs/en/07-coderabbit.md`) is defined in doc 07, not here.
