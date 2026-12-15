# 05 — Remediation plan (truth pass, 2026-12-15)

Status: **current plan of record** for closing the gap between the written
design and the lab as it actually exists on the host. Epic: **#1**.
Documentation truth pass: **#2**. Evidence rules for every run claimed under
this plan: [`docs/en/06-evidence-policy.md`](06-evidence-policy.md).
**M0 and M1 are complete (2026-12-15; #9–#12 closed); next is M2 (#13/#14),
in parallel with M3.** A live host-reboot persistence test is still pending
(profiles/sysctl are persisted; do not claim full G1 reboot proof yet).

> French twin: [`docs/fr/05-remediation-plan.md`](../fr/05-remediation-plan.md)

## 1. Current verdict summary

- **Design: strong and complete.** Research protocol, address plan,
  equivalence matrix, experiment protocols E01–E08, runbooks, report skeleton
  and bilingual structure (`docs/en/01-research-protocol.md`,
  `docs/en/02-address-plan.md`, `docs/en/04-equivalence-matrix.md`,
  `experiments/`) are in place and internally consistent.
- **Implementation: M0 and M1 complete (2026-12-15), not at Phase 0.** On
  2026-12-15 the host had KVM/libvirt, Docker and Ansible installed; pfSense
  CE 2.7.2 unattended installation was solved; FW1 and FW2 had base
  configurations installed on their disks
  (`/var/lib/libvirt/images/pfsense-ha-fw1.qcow2`,
  `pfsense-ha-fw2.qcow2`). M1 then delivered the persistent host network
  (NetworkManager profiles `lab-br-lan`/`lab-br-sync`/`lab-br-cloud` +
  `lab-lan-shim`/`lab-cloud-shim`, all autoconnect; sysctl
  `net.ipv4.ip_forward=1` in `/etc/sysctl.d/99-pfsense-ha-lab.conf`),
  provisioning scripts committed under `infra/kvm/provision/`, and the
  scoped no-argument root bootstrap `infra/kvm/root-bootstrap.sh` executed
  successfully via `/etc/sudoers.d/90-pfsense-ha-lab` (exact script path
  only; no `NOPASSWD:ALL`, no `pkexec`). The golden sequence passed:
  `verify` 10 PASS / 0 FAIL / 0 SKIP, config backups exported outside the
  repo to `/home/nkz/.local/share/pfsense-ha-lab/backups/20261215T102415Z`
  (0700/0600, `SHA256SUMS` verified), and golden snapshots `fw1-clean`,
  `fw2-clean` and `fw-clean` exist on both domains. Both VMs were left shut
  off.
- **The earlier ephemeral loss is now historical.** After the 2026-12-15
  host reboot the pre-M1 bridges/shims/NAT and `/tmp` helpers were lost;
  M1 replaced them with the persisted profiles above. With the VMs shut off
  the bridges are `DOWN`/`NO-CARRIER` and the shims `LOWERLAYERDOWN` (no
  `inet` until a VM provides carrier, then they reconnect automatically —
  live-verified with a fw1 test start). No host NAT exists yet (M2/#13) and
  no satellite containers are deployed (#17 decision approved; build still
  pending). A live host-reboot persistence test has **not** been run yet:
  profiles/sysctl are persisted, but full G1 reboot proof is still pending.
  See the verified facts in
  [`docs/en/00-host-inventory.md`](00-host-inventory.md).
- **No experiment evidence yet.** Golden snapshots exist, but there is no
  `ha-working`/`services-ready` snapshot, no `results/raw/<run-id>/`
  evidence, and **zero experiments have been run**. The M1 golden `verify`
  is build verification, not experiment evidence. Nothing experimental may
  therefore be claimed as measured.
- **Repository and docs were stale at the truth pass — since corrected.**
  The READMEs then still said “Phase 0 scaffold only. No images…”, and the
  host inventory described 2026-12-12 preliminary values (13 GB free disk,
  `virsh`/`ansible` missing) that no longer held on 2026-12-15. This plan,
  #2, was the correction, and the M1 status above supersedes its original
  pre-M1 framing.
- **Binding constraints have moved again.** Disk and RAM are not scarce
  (see inventory), and persistence basics / the privileged-bootstrap path
  are delivered by M1. What blocks trustworthy work now is **M2
  NAT/connectivity** (#13/#14: Internet, DNS, package installs) and **M3 HA
  configuration** (#15–#17), plus the still-pending live reboot-persistence
  test noted above.

## 2. Remediation principles

1. **Fix root causes first.** Persistence and golden state (M1, complete),
   cloud NAT (M2) and HA configuration (M3) are fixed before any experiment
   is presented as evidence — sequencing is in §4.
2. **Everything persistent lives in the repo.** Host network definitions,
   provisioning scripts, domain XML, nftables/Docker rules and runbooks are
   version-controlled; `/tmp` helpers and one-off shell history are not a
   build system. If it is not in the repo, it does not survive a reboot and
   cannot be reviewed.
3. **Single reviewed root bootstrap — delivered in M1 (#12).** Privileged
   host setup goes through **one** reviewed, idempotent, no-argument root
   path (`infra/kvm/root-bootstrap.sh`) authorized only via the scoped
   sudoers drop-in `/etc/sudoers.d/90-pfsense-ha-lab` for that exact script
   (no `NOPASSWD:ALL`, no `pkexec` dialogs). It was executed successfully;
   rerun is idempotent.
4. **Snapshots before every experiment.** Restore a named golden/`ha-working`
   snapshot before each run (protocol rule 2); never experiment on the only
   copy of a known-good state.
5. **Append-only evidence schema.** Raw evidence per run in
   `results/raw/<run-id>/` with `metadata.json` (UTC time, versions, config
   SHA-256, snapshot name, git commit); corrections are new run-ids, never
   edits. Contract: [`docs/en/06-evidence-policy.md`](06-evidence-policy.md)
   (#5).
6. **Issue-driven, PR-only workflow with required CI.** Work is tracked in
   GitHub issues (#1–#27), lands by pull request only — `main` is protected —
   and must pass required checks (`make check` locally; CI per #4), CodeRabbit
   review/approval, and approval before merge. No direct pushes to `main`.
   CodeRabbit details live in
   [`docs/en/07-coderabbit.md`](07-coderabbit.md) / `CONTRIBUTING.en.md`.
7. **No fabricated results.** A claim without linked evidence (logs/pcaps/
   `metadata.json` under `results/raw/`) is a plan or a hypothesis, not a
   result. Stale statements are corrected or dated, never silently kept.
8. **EN/FR twins.** Every human-facing document in this plan exists in English
   and French with the same structure; `make check-i18n` enforces pairing.

## 3. Phased plan M0–M5

Priority key: **P0** = blocks the next milestone or any experiment claim;
**P1** = required to close its milestone; **P2** = stretch/optional unless
explicitly re-scoped (§6).

### M0 — Repository hygiene & CI — **complete 2026-12-15**

| Issue | Priority | Work |
|---|---|---|
| #1 | P0 | Epic: remediation/resumption of the lab (tracking issue for M0–M5) |
| #2 | P0 | Documentation truth pass: this plan + verified host inventory + README status (this work) |
| #3 | P0 | Workflow/templates/branch protection: issue & PR templates, `CONTRIBUTING` docs, protected `main` (PR-only) |
| #4 | P0 | Strong CI: required checks on every PR (at minimum `make check` — i18n pairing + XML sanity), failing closed |
| #5 | P0 | Evidence contract: `docs/en/06-evidence-policy.md` (+ FR twin) defining the append-only schema |
| #7 | P1 | Unattended-install record: as-built pfSense CE 2.7.2 unattended install (`preseed`/answer file, ISO/diag-ISO provenance, hashes) so FW1/FW2 can be rebuilt, not just remembered |
| #8 | P1 | Config/doc drift: audit domain XML, compose, scripts, runbooks and docs against the as-built host/VMs; fix or date every divergence |

### M1 — Host persistence & golden state — **implemented and live-verified 2026-12-15; #9–#12 closed**

| Issue | Priority | Work |
|---|---|---|
| #9 | P0 | Persistent, idempotent host network: `br-lan`/`br-cloud`/`br-sync` + `lan-shim`/`cloud-shim` defined in version-controlled config (NetworkManager, as recorded in the inventory/runbook), applied idempotently — **closed 2026-12-15**: profiles `lab-br-lan`/`lab-br-sync`/`lab-br-cloud`/`lab-lan-shim`/`lab-cloud-shim` persisted with `autoconnect=yes`, STP/multicast snooping off, sysctl `ip_forward=1` persisted; live reboot test still pending, so full G1 reboot proof is not claimed |
| #10 | P0 | Restore VMs/backups and take golden snapshots: bring FW1/FW2 up with their base configs (or rebuild per #7), verify, then snapshot `fw1-clean`, `fw2-clean` and combined `fw-clean` — **closed 2026-12-15**: golden `verify` 10 PASS / 0 FAIL / 0 SKIP, config backups exported outside the repo (`…/backups/20261215T102415Z`, `SHA256SUMS` verified), snapshots `fw1-clean`/`fw2-clean`/`fw-clean` on both domains, VMs left shut off |
| #11 | P0 | Provisioning scripts in repo: every host/VM-affecting step from the lost ephemeral session re-created as reviewed scripts in `infra/` (check-only default, explicit apply), nothing rebuilt only in `/tmp` — **closed/delivered 2026-12-15**: scripts committed under `infra/kvm/provision/` |
| #12 | P0 | Single reviewed root bootstrap path: one audited root entry point (passwordless-scoped or operator-run, per §6 decision) replacing repeated GUI `pkexec` dialogs — **closed/delivered and executed 2026-12-15**: single no-argument `infra/kvm/root-bootstrap.sh` under scoped sudoers `/etc/sudoers.d/90-pfsense-ha-lab` (exact path only, no `NOPASSWD:ALL`, no `pkexec`); installed missing packages, rerun idempotent |

### M2 — Cloud connectivity & tooling — **open (next)**

| Issue | Priority | Work |
|---|---|---|
| #13 | P0* | NAT/Internet path diagnosis and fix: investigate Docker/libvirt `FORWARD` drop semantics (`DOCKER-USER` chain), zero-reply symptoms; prove the path with `tcpdump`/`conntrack` on host and pfSense; persist the corrected rules in repo (nftables). *P0 for any Internet/DNS/apt/`pfSense-pkg` claim; core E02/E03 (§4) can run without external Internet. |
| #14 | P1 | pfSense-pkg `sudo` / Ansible prerequisites: make the `pfsensible.core` automation path work on the pfSense guests (e.g. pkg-sudo prerequisite) reproducibly, recorded as scripts/playbooks in repo |

### M3 — HA configuration & services

| Issue | Priority | Work |
|---|---|---|
| #15 | P0 | pfsync / XMLRPC / CARP (gates G3–G5): Filter Host IDs, state sync, config sync FW1→FW2 only, LAN+WAN CARP VIPs; snapshot `ha-working` once G3–G5 pass together |
| #16 | P0 | Kea HA, NAT to WAN VIP, DNS and services (gate G6): DHCP leases via LAN CARP VIP, Kea HA both-online, outbound NAT translated to WAN CARP VIP, client reaches web/DNS (and Internet once #13 is proven); snapshot `services-ready` |
| #17 | P1† | Satellite containers + topology/equivalence instructor decision: `web`/`dns`/`client`/`syslog` (+ optional `kali`) on macvlan/`br-lan` and cloud tester on `br-cloud`; confirm KVM/container deviations D1/D2 with the instructor (§6). **Decision resolved/approved 2026-12-15** (hybrid non-VirtualBox architecture accepted); containers themselves are **still undeployed**. †Containers block client/web tests. |

### M4 — Harness & experiments

| Issue | Priority | Work |
|---|---|---|
| #18 | P0 | Harness: steady-state gate (`check_steady_state.sh`), evidence collector (`collect_evidence.sh`, schema per #5), fault injector (`inject_fault.sh`) — exercised end-to-end, unaided (gate G7) |
| #19 | P0 | E01 baseline + XMLRPC sync latency (first experiment; precondition for E02–E07) |
| #20 | P1 | E02 planned failover (maintenance mode) |
| #21 | P1 | E03 unplanned failover (power-off) |
| #22 | P1 | E04 pfsync ablation (derived snapshot `ha-working-pfsync-off`) |
| #23 | P1 | E05 link loss (LAN/WAN/SYNC asymmetry) |
| #24 | P1 | E06 Kea DHCP HA failover |
| #25 | P1 | E07 WAN VIP port-forward |
| #26 | P2 | E08 timing sensitivity (advbase/skew economics) — optional/stretch, only per §4/§6 |

### M5 — Report, video & defense

| Issue | Priority | Work |
|---|---|---|
| #27 | P0 (M5) | Final report written **from evidence** in `results/raw/` (names/matricules completed, deviations D1/D2 and threats to validity stated), 3-minute video, instructor sign-off on equivalence deviations and submission |

## 4. Ordering / sequencing rules (“fix what’s wrong first”)

- **No experiments until M3 HA configuration is done — and G1/G2 evidence is
  complete.** M0/M1 implementation is complete (2026-12-15: persistent
  NetworkManager profiles/sysctl, provisioning + scoped bootstrap, golden
  verify 10/10, golden snapshots/backups, VMs left shut off), but the live
  host-reboot persistence test for G1 has not been run yet and the satellite
  containers are undeployed, so full G1 proof must not be claimed. E01 still
  needs working HA (#15) before it can run. An experiment run on ephemeral
  host state cannot be repeated, so it would not be evidence.
- **Critical path:** `M0 → M1 (done) → M3 → M4 → M5`, with **M2 diagnosis
  (#13/#14, open/next) in parallel with M3**. M2 must finish before any claim
  that needs the Internet (package installs, external DNS, cloud
  reachability), but it does not block core CARP/pfsync failover work.
- **E01 before E02–E07.** E01 (#19) is the baseline/XMLRPC proof that steady
  state and sync work; every later experiment restores from the state E01
  validates. Within M4, run in numeric order unless an issue records a
  justified deviation.
- **E08 only if E01–E07 are complete or explicitly de-scoped.** E08 (#26) is a
  stretch timing study; it must never displace a required experiment or the
  report.
- **M3 #15 precedes #19.** E01 needs working HA configuration (G3–G5:
  pfsync, XMLRPC, CARP, snapshot `ha-working`), so #15 lands before E01.
- **Containers (#17) are needed for client/web tests — still undeployed.**
  The #17 equivalence decision is resolved/approved (2026-12-15), but
  building the satellite containers remains M3 work. E01–E03 can be
  evidenced host↔FW↔FW and with shims, but client/DNS/web dependent variables
  (and E06/E07 in full) need the satellite containers on `br-lan`/`br-cloud`.
- **M2 #13 is needed for Internet/apt/pkg and DNS claims, not strictly for
  core E02/E03.** Planned/unplanned CARP failover on the internal segments
  does not require external reachability; NAT-to-WAN-VIP-to-Internet and
  package-install claims do.
- **Snapshots gate promotion:** `fw1-clean`/`fw2-clean`/`fw-clean` (M1,
  **now present on both domains**) → `ha-working` (M3/#15, pending) →
  `services-ready` (M3/#16, pending) → per-experiment derived snapshots
  (e.g. `ha-working-pfsync-off` for E04). Never overwrite a golden snapshot
  in place; derive a new one.

## 5. Build gates G0–G7

Gates are as defined in `docs/en/01-research-protocol.md`; the table adds the
remediation issue(s) that close each gate and the evidence required — a gate
is passed only with that evidence linked from its issue/PR.

| Gate | Criterion (protocol) | Closing issue(s) | Evidence required |
|---|---|---|---|
| G0 host | KVM/libvirt present; inventory recorded; disk headroom re-checked | #2, #8, #10 | Verified 2026-12-15 inventory (this repo); `virsh -c qemu:///system list --all` showing `fw1`/`fw2` defined; disk figures showing headroom |
| G1 bridges | `br-lan`/`br-sync`/`br-cloud` + shims persist; throwaway container reachable on LAN and cloud | #9, #11, #12 | Version-controlled network config in repo (done in M1: NM profiles `lab-*` autoconnect + sysctl persisted, verified with VMs off / fw1 test start); **`ip -br link`/`ip addr` after a live reboot still pending** (persistence proof not yet run — do not claim full G1); container ping/DNS log via `br-lan` and `br-cloud` still pending (containers undeployed, #17) |
| G2 golden FW1/FW2 | Fresh installs, identical interface order, SYNC pings both ways | #7, #10, #11 | Rebuild record (#7); snapshots `fw1-clean`, `fw2-clean`, `fw-clean` listed by `virsh snapshot-list` (**done 2026-12-15**, golden verify 10 PASS / 0 FAIL / 0 SKIP); SYNC ping both ways; config SHA-256 recorded (never `config.xml` in git; backups outside repo, `…/backups/20261215T102415Z`, `SHA256SUMS` verified) |
| G3 pfsync | Both Filter Host IDs in state-sync status on both nodes | #15 | Status output/screenshots on FW1 and FW2 showing both IDs (`1` and `2`) |
| G4 XMLRPC | Alias created on FW1 appears on FW2 | #15, proven by #19 | Alias-created-on-FW1 / appears-on-FW2 log with timestamps (E01 poll log) |
| G5 CARP | FW1 MASTER / FW2 BACKUP for both VIPs; no INIT, no double-MASTER | #15 | `Status > CARP` (or CLI equivalent) on both nodes for 10.10.20.254 and 10.10.10.254; snapshot `ha-working` |
| G6 services | Lease via VIP; Kea HA online; NAT via WAN VIP; client reaches Internet + web | #16, #13, #17 | DHCP lease via LAN CARP VIP; Kea HA both-online status; NAT proof translated to WAN CARP VIP (state table/`tcpdump`); client→web and (post-#13) client→Internet logs; snapshot `services-ready` |
| G7 harness | E01 executes unaided end-to-end | #18, #19 | Steady-state gate pass, `results/raw/<run-id>/` with `metadata.json` per evidence policy, fault-injector/evidence-collector logs; E01 repetitions with median/IQR |

## 6. Open decisions / blockers (for the user / instructor)

1. **Instructor confirmation of KVM/container equivalence deviations (#17) —
   resolved/approved 2026-12-15.** Deviations D1 (KVM instead of VirtualBox)
   and D2 (dnsmasq container instead of AD/DNS VM), plus container satellites
   generally (`docs/en/04-equivalence-matrix.md`), were confirmed with the
   instructor on 2026-12-15 as acceptable for Subject 8: the hybrid
   architecture (KVM/libvirt pfSense VMs + containerized satellite services
   instead of literal VirtualBox/Windows/AD/Elastic VMs) is accepted. The
   *equivalence claim* is therefore closed on that basis; building the
   satellite containers themselves remains implementation work under #17.
2. **Root automation approach (#12) — resolved and executed 2026-12-15.**
   Privileged host setup goes through a single reviewed, no-argument
   `infra/kvm/root-bootstrap.sh` entrypoint, authorized only via the scoped
   `sudoers` file `/etc/sudoers.d/90-pfsense-ha-lab` permitting that exact
   script alone (no `NOPASSWD:ALL`, no GUI polkit `pkexec` dialogs in the
   build path). The bootstrap was executed successfully (#12 closed/
   delivered): it installed the missing host packages, persisted the
   NetworkManager profiles and sysctl, and its rerun is idempotent.
3. **Scope of E08 and Elastic (#26 and matrix).** Confirm whether E08 timing
   sensitivity and a full Elastic stack are in scope, stretch goals, or
   de-scoped. Default until decided: E08 P2/stretch, Elastic replaced by the
   `syslog` container (partial fidelity, per matrix).
4. **Report language and video plan (#27).** Which language(s) the final
   report is submitted in (EN, FR, or bilingual), who appears in the 3-minute
   video, and how names/matricules and instructor sign-off are recorded.
   The report skeleton exists bilingually (`report/main.en.md` /
   `report/main.fr.md`); the decision fixes the submission artefact, not the
   evidence.

## 7. Definition of done, per milestone

- **M0 done (2026-12-15) when:** #3 templates/protection are live (`main`
  PR-only), #4 CI is required and green on a test PR, #5 evidence policy is
  merged, #2/#7/#8 are merged (truthful README/inventory, as-built install
  record, drift audit closed or dated), and `make check` passes on `main`.
  **M0 is marked complete 2026-12-15.**
- **M1 implemented/live-verified (2026-12-15; #9–#12 closed):** persistent
  NetworkManager profiles/sysctl are applied from version-controlled config
  (#9/#11/#12, scoped bootstrap executed), FW1/FW2 were verified (10 PASS /
  0 FAIL / 0 SKIP) and golden snapshots `fw1-clean`/`fw2-clean`/`fw-clean`
  plus outside-repo config backups exist (#10), VMs left shut off, SYNC
  pinging both ways evidenced in the golden run (G2). **Still pending under
  M1/G1:** the live host-reboot persistence test (profiles/sysctl are
  persisted, but that reboot run has not been done — full G1 reboot proof
  not claimed) and container reachability on LAN/cloud (containers
  undeployed, M3/#17).
- **M2 done when:** #13 path is proven with `tcpdump`/`conntrack` captures
  attached to the issue and the fix persisted in repo (no zero-reply mystery
  remains unexplained), and #14 Ansible/`pfsensible.core` prerequisites run
  reproducibly against both guests.
- **M3 done when:** G3–G5 are evidenced and `ha-working` exists (#15), G6 is
  evidenced and `services-ready` exists (#16), satellite containers run at
  their fixed IPs (#17), and the instructor decision in §6.1 is recorded
  (accepted, or VMs added back).
- **M4 done when:** #18 harness passes G7 unaided; E01 (#19) meets its pass
  criteria at n=5; E02–E07 (#20–#25) each have their repetitions in
  `results/raw/<run-id>/` with median/IQR/min/max reported; E08 (#26) is
  either evidenced or formally de-scoped in its issue.
- **M5 done when:** #27 report (from evidence, names/matricules, deviations
  and limitations stated) and the 3-minute video are submitted, and
  instructor sign-off is recorded against #17/#27.

## 8. Cross-references

- Research protocol and gates G0–G7: [`docs/en/01-research-protocol.md`](01-research-protocol.md)
- Address plan: [`docs/en/02-address-plan.md`](02-address-plan.md)
- Equivalence matrix (deviations D1/D2): [`docs/en/04-equivalence-matrix.md`](04-equivalence-matrix.md)
- Host inventory (verified 2026-12-15): [`docs/en/00-host-inventory.md`](00-host-inventory.md)
- Evidence policy: [`docs/en/06-evidence-policy.md`](06-evidence-policy.md) (#5)
- CodeRabbit review: [`docs/en/07-coderabbit.md`](07-coderabbit.md)
- Experiments E01–E08: `experiments/E0X/README.en.md`
