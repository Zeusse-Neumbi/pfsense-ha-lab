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
the run-id. The run-id timestamp must be a real UTC calendar time and must
equal `started_utc` (strict RFC 3339, normalized to UTC).

`harness/collect_evidence.sh <E0X> <run-id> <artifact> [artifact...]` creates
the run directory and a schema-valid `metadata.json`, copying artifacts that
are not already inside the run directory and recording each artifact's
SHA-256 and byte size. It requires `HYPOTHESIS`, `OPERATOR`,
`PFSENSE_VERSION`, `CONFIG_SHA256_FW1`, `CONFIG_SHA256_FW2` (64-hex) and
`SNAPSHOT` in the environment (`NOTES` optional, `GIT_COMMIT` overridable,
otherwise `HEAD`), derives `started_utc` from the run-id, validates the
metadata with `tools/check_evidence.py`, and refuses to overwrite an
existing run. An artifact recorded as `metadata.json` is refused. The
planned metadata is validated against hashes computed from the source
files before the run directory is touched; a per-run lock serializes
collectors for one run-id from artifact planning through publication and
rollback, so a losing collector leaves a published run and its artifacts
intact; the run is then staged in a unique temporary directory outside
`results/raw` but on the same filesystem and published by an atomic
rename (when the run directory already holds in-place artifacts,
external copies are created exclusively and `metadata.json` is held in
a hidden temporary file until the live check passes, then atomically
linked into place — it never exists before validation). Copies made by
the collector — staged copies, live copies into a pre-existing run
directory, and the `metadata.json` files — are created exclusively with
owner-only (`0600`) permissions, so neither the process umask nor a
readable source widens access to a private capture; the atomic rename
publishes the staged `0600` copies unchanged. The collector runs no
checkout-wide validation after publication: that scan is left to
`make check`, so an unrelated invalid directory in `results/raw` cannot
fail an already-published valid run. Publication is validated in
require-present mode (`--require-present-artifacts`) before the commit
point — the staged run before the atomic rename, and the live run
before its metadata is linked into place: every artifact, captures
included, must be present on disk with a matching hash and byte size at
publication — a capture that moved or vanished after its staged copy
was validated fails the live check and the run is rolled back, instead
of publishing a hash whose bytes are gone. In both workflows
`metadata.json` is invisible to checkout readers until validation has
passed (staging outside `results/raw`, or the hidden temporary file
plus atomic link), and there is no validation or rollback after the
commit point (the rename or the link), so a run a checkout reader
accepts is never retracted by the collector. On failure before the
commit point the staging directory, the hidden temporary metadata
file, and any file this invocation copied into a pre-existing run
directory are removed (pre-existing artifacts are preserved), so no
partial run is left behind and the same run-id can be retried;
concurrent collectors for one run-id cannot overwrite each other's run.

## Metadata contract

Every run directory contains `metadata.json`, validated against
`results/metadata.schema.json` (JSON Schema draft 2020-12). Required fields:

| Field | Meaning |
|---|---|
| `run_id` | run-id above; must equal the directory name |
| `experiment_id` | one of `E01`…`E08`; must match the run-id |
| `hypothesis` | e.g. `H1`, or `H0-baseline` for the control condition |
| `started_utc` | run start, strict RFC 3339 date-time; normalized to UTC it must equal the run-id timestamp |
| `operator` | who ran the experiment (non-empty) |
| `git_commit` | commit the harness/docs correspond to (7–40 lowercase hex) |
| `snapshot` | VM snapshot restored before the run (e.g. `ha-working`, non-empty) |
| `pfsense_version` | pfSense version under test (non-empty) |
| `config_sha256` | object with `fw1` and `fw2`, each a 64-hex SHA-256 of that node's `config.xml` — hashes only, never the config |
| `notes` | free text; corrections reference the superseded run here |
| `artifacts` | non-empty array (`minItems: 1`) of `{path, sha256}` objects (optional `bytes` integer): every artefact of the run with its SHA-256; paths are relative to the run directory, with no absolute paths, `..` segments, or duplicates |

Additional properties are allowed everywhere for forward compatibility (new
fields must still be documented when the schema is next revised).

`python3 tools/check_evidence.py` is a self-contained, stdlib-only validator
for this schema and runs as part of `make check`. Artifact hashing streams
files (and git blobs) in 1 MiB chunks, so verifying a large capture never
requires loading it whole into memory. It also verifies the
SHA-256 (and `bytes`, when declared) of every artifact file present under
the run directory or tracked in git; an unreadable artifact file is an
error, and a symlinked artifact (or a path resolving outside the run
directory, e.g. through a symlinked subdirectory) is rejected without
reading the target, so metadata cannot make the validator read files
outside the evidence store; a symlinked `metadata.json` is rejected
the same way. Only `.pcap`/`.pcapng` captures absent from
disk and git (gitignored) are checked for hash format only — an absent
non-capture artifact fails validation. That absent-capture allowance is
for this
standalone/CI checkout check (`make check`), which validates committed
evidence whose captures legitimately stay on the original host; the
collector's own live/publication validation instead requires every
artifact to be present on disk (require-present mode, above), because
at collection time the operator supplied the bytes. An empty store
(only `results/raw/.gitkeep`) passes.

## Append-only rule

- Existing runs are immutable: never edit, rename, or delete any file under
  `results/raw/<run-id>/` once committed. Supersede a run with a new run-id
  and reference the old one in `notes`.
- CI enforces this with `tools/check_evidence_policy.py` in strict mode
  (`--strict` / `EVIDENCE_REQUIRE_BASE=1`, so an unresolvable non-zero base
  fails closed), which diffs `results/raw/` against the PR base via its
  merge-base (three-dot, `--merge-base`, for pull requests) or the previous
  `main` commit on push: any deletion/modification/rename of a pre-existing
  path fails (copies/renames are judged by their destination), and additions
  are allowed only inside a new run directory that includes a schema-valid
  `metadata.json`. `results/raw/.gitkeep` may be added or updated freely.

## Artifact hashing and captures

- Text logs and `metadata.json` are committed. Large captures
  (`*.pcap`/`*.pcapng`) are gitignored and stay on the host; their SHA-256
  (and byte size) is recorded in `metadata.json` `artifacts`, so the report
  stays verifiable without bloating git. `tools/check_hygiene.py` fails if
  a capture or disk image is ever tracked.
- Verify an artefact locally with `sha256sum <file>` against the recorded
  hash before analysing it.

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
