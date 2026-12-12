# 03 — Build log (lab notebook)

Chronological append-only notebook. Mistakes and dead ends are recorded, not
deleted — they are part of the method (see protocol §5).

| Date (UTC) | Phase | Action / observation | Result |
|---|---|---|---|
| 2026-12-12 | 0 scaffold | Repository created (docs, templates, harness stubs). No downloads, no installs, no VMs/containers created. Preliminary host facts measured read-only (see `00-host-inventory.md`): 15 Gi RAM, 13 GB disk free (tight), `/dev/kvm` present, `virsh`/`ansible` missing. | Scaffold committed; `make check` green (to verify at first run) |

<!-- Append new rows above this comment. Keep timestamps in UTC. -->
