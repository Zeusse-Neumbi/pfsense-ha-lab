# 05 — Remediation plan (truth pass, 2026-12-15)

Status: **current plan of record** for closing the gap between the written
design and the lab as it actually exists on the host. Epic: **#1**.
Documentation truth pass: **#2**. Evidence rules for every run claimed under
this plan: [`docs/en/06-evidence-policy.md`](06-evidence-policy.md).
**M0, M1 and M2 are complete (M0/M1 2026-12-15; M2 verified 2026-12-16;
#13/#14 verified); M3 is complete and verified: #15 (G3–G5, `ha-working`
snapshot, 2026-12-16), #17 (containers at fixed IPs, connectivity matrix
26/26 PASS, WAN VIP ping rule synced, 2026-12-17) and #16 (pair upgraded to
CE 2.9.2, Kea DHCP HA, DNS via LAN VIP, outbound NAT to WAN VIP, snapshot
`services-ready`, 2026-12-17).** Live host-reboot persistence was verified on
2026-12-16; G1 container reachability and G6 services were verified on
2026-12-17 (`check-connectivity.sh` 26/26 PASS; DHCP lease and DNS via VIP).
M4 harness (#18) is implemented and live-verified (2026-12-17); experiments
E01–E08 are evidenced (2026-12-17; E04 de-scoped 2026-12-17 and reinstated/
verified 2026-12-18), so M4 is complete and only M5 (#27 report, video and
sign-off) remains.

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
  live-verified with a fw1 test start). Host NAT now exists and is persisted
  (M2/#13 verified 2026-12-16, re-verified 2026-12-17 after #108: explicit
  iptables-nft SNAT to the uplink IPv4 with bridge-netfilter calls disabled,
  `pfsense-ha-lab-nat.service`), and the satellite containers are deployed
  (M3/#17 verified 2026-12-17: six digest-pinned containers at fixed IPs,
  connectivity matrix 26/26 PASS). A live host-reboot persistence test was
  run on 2026-12-16: profiles/shims, `ip_forward` and the NAT service came
  up automatically; container reachability on LAN/cloud is verified by
  `check-connectivity.sh` (26/26 PASS; #16 DHCP lease and DNS via VIP were
  verified on 2026-12-17 on the upgraded CE 2.9.2 pair).
  See the verified facts in
  [`docs/en/00-host-inventory.md`](00-host-inventory.md).
- **Experiment evidence now exists (M4, 2026-12-17/18).** `results/raw/`
  contains complete runs for E01–E08 (analyzer: E01 n=5, E02 n=10, E03 n=10,
  E04 n=10 (5 per pfsync cell), E05 n=15, E06 n=10, E07 n=7 with r06
  superseded by r07, E08 n=25 across profiles A/B/C); E05's WAN cell is a
  valid falsification of H4 (see #23), and E04 (#22) was de-scoped on
  2026-12-17 then reinstated per user request and verified 2026-12-18 (H2
  supported: pfsync ON survived 5/5, OFF broke 5/5). The M1 golden `verify`
  and the M3 live checks are build verification, not experiment evidence;
  the M4 runs above are.
- **Repository and docs were stale.** The READMEs still said “Phase 0 scaffold
  only. No images…”, and the host inventory still described 2026-12-12
  preliminary values (13 GB free disk, `virsh`/`ansible` missing) that no
  longer held on 2026-12-15. This plan, #2, was the correction, and the M1
  status above supersedes its pre-M1 framing.
- **Binding constraints have moved.** Disk (and RAM) are no longer the scarce
  resources (see inventory). M0–M3 are complete and verified (M3 completed
  2026-12-17 with #16), including the upgraded CE 2.9.2 pair, Kea DHCP HA,
  DNS and WAN-VIP NAT (`services-ready`). The M4 harness (#18) is implemented
  and live-verified (2026-12-17); E01–E08 are evidenced (E04 reinstated
  2026-12-18), M4 is complete, and M5 (#27) remains.

## 2. Remediation principles

1. **Fix root causes first.** Persistence and golden state (M1, complete),
   cloud NAT (M2) and HA (M3) are fixed before experiments are presented as
   evidence — sequencing is in §4.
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
   approval (or a documented human override per
   [`docs/en/07-coderabbit.md`](07-coderabbit.md)), and approval before merge.
   No direct pushes to `main`.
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
| #9 | P0 | Persistent, idempotent host network: `br-lan`/`br-cloud`/`br-sync` + `lan-shim`/`cloud-shim` defined in version-controlled config (NetworkManager, as recorded in the inventory/runbook), applied idempotently — **closed 2026-12-15**: profiles `lab-br-lan`/`lab-br-sync`/`lab-br-cloud`/`lab-lan-shim`/`lab-cloud-shim` persisted with `autoconnect=yes`, STP/multicast snooping off, sysctl `ip_forward=1` persisted; live reboot persistence verified 2026-12-16 (see M2 evidence), container reachability still pending, so full G1 proof is not claimed |
| #10 | P0 | Restore VMs/backups and take golden snapshots: bring FW1/FW2 up with their base configs (or rebuild per #7), verify, then snapshot `fw1-clean`, `fw2-clean` and combined `fw-clean` — **closed 2026-12-15**: golden `verify` 10 PASS / 0 FAIL / 0 SKIP, config backups exported outside the repo (`…/backups/20261215T102415Z`, `SHA256SUMS` verified), snapshots `fw1-clean`/`fw2-clean`/`fw-clean` on both domains, VMs left shut off |
| #11 | P0 | Provisioning scripts in repo: every host/VM-affecting step from the lost ephemeral session re-created as reviewed scripts in `infra/` (check-only default, explicit apply), nothing rebuilt only in `/tmp` — **closed/delivered 2026-12-15**: scripts committed under `infra/kvm/provision/` |
| #12 | P0 | Single reviewed root bootstrap path: one audited root entry point (passwordless-scoped or operator-run, per §6 decision) replacing repeated GUI `pkexec` dialogs — **closed/delivered and executed 2026-12-15**: single no-argument `infra/kvm/root-bootstrap.sh` under scoped sudoers `/etc/sudoers.d/90-pfsense-ha-lab` (exact path only, no `NOPASSWD:ALL`, no `pkexec`); installed missing packages, rerun idempotent |

### M2 — Cloud connectivity & tooling — **complete and verified 2026-12-16; #13/#14 verified**

| Issue | Priority | Work |
|---|---|---|
| #13 | P0* | NAT/Internet path diagnosis and fix: investigate Docker/libvirt `FORWARD` drop semantics (`DOCKER-USER` chain), zero-reply symptoms; prove the path with `tcpdump`/`conntrack` on host and pfSense; persist the corrected rules in repo (nftables). *P0 for any Internet/DNS/apt/`pfSense-pkg` claim; core E02/E03 (§4) can run without external Internet. — **verified 2026-12-16**: root cause was no host masquerade/forward rule for 10.10.10.0/24 (`cloud-nat.nft` never applied); persisted as `pfsense-ha-lab-nat.service` and reboot-persistence verified, guest DNS/TCP/HTTPS checks passed; evidence `results/raw/20261216T133414Z-m2-r01/` (`host-nat-diagnosis.txt`, `guest-connectivity.txt`, `reboot-persistence.txt`), config backup `20261216T133613Z` SHA-256 fw1 `118c5f4a06abbe358b1218120b7f7cc43c330354a212dee41f3584bfa830f0f0`, fw2 `f90d05ab8460d27da861d0502e449473e81c9757726bd1dcf2e6e934c7a595e4` — **re-verified 2026-12-17 after #108 regression**: br_netfilter double-traversed bridge→macvlan cloud-shim frames (bridged pass then routed pass), binding conntrack/NAT to the bridged pass so VM egress left un-SNATed after the host Wi-Fi lease changed; fixed persistently by disabling `net.bridge.bridge-nf-call-{iptables,ip6tables,arptables}` (sysctl.d + modules-load.d, re-asserted by the NAT loader on reload, verified by host-bridges/root-bootstrap), evidence `results/raw/20261217T020440Z-m2-r02/` (FW1/FW2 ping/DNS/TCP/HTTPS, container checks, labeled cloud-shim vs wlp0s20f3 capture showing 172.27.156.107 SNAT, persistence), config backup `20261217T020335Z` SHA-256 fw1 `e26afb5e56a5bd31506cb58773e5551f5f4bc0411be73fd42d539d5b648d39a5`, fw2 `c1f2827e9a367ee5744cc724c5fe931ca21502bc396a63abac2481d93b3c55ca` |
| #14 | P1 | pfSense-pkg `sudo` / Ansible prerequisites: make the `pfsensible.core` automation path work on the pfSense guests (e.g. pkg-sudo prerequisite) reproducibly, recorded as scripts/playbooks in repo — **verified 2026-12-16**: offline sudo side-load with pinned SHA-256 packages on both nodes (repo DNS had no A/AAAA record), `check-ha.yml` exit 0 with `fw1`/`fw2` PLAY RECAP `ok=7 changed=0 failed=0`; pins in `infra/ansible/pfsense-packages.yml` and `requirements.yml` |

### M3 — HA configuration & services — **complete and verified 2026-12-17** (#15 2026-12-16, #17 2026-12-17, #16 2026-12-17)

| Issue | Priority | Work |
|---|---|---|
| #15 | P0 | pfsync / XMLRPC / CARP (gates G3–G5): Filter Host IDs, state sync, config sync FW1→FW2 only, LAN+WAN CARP VIPs; snapshot `ha-working` once G3–G5 pass together — **verified 2026-12-16**: three SYNC pass rules on both, SYNC pings both ways, `pfsync0` UP/RUNNING `syncdev: vtnet2` with crossed `syncpeer` and `syncok=1`; `pfctl -sc` shows Creator IDs `1` and `2` only; FW1-only XMLRPC target (password masked) and probe alias `HA_SYNC_PROBE_M3` reached fw2 in 3.753 s / 3.5 s rerun (limit 10 s), FW2 has no target/credentials; FW1 MASTER / FW2 BACKUP on LAN VHID1 10.10.20.254 and WAN VHID2 10.10.10.254, no INIT/double-MASTER; `verify-ha.yml` `ok=16 changed=0 failed=0` on both; pair snapshot `ha-working` (disk-only, VMs shut off) with config backup `20261216T180748Z` SHA-256 fw1 `2b53a2a0dbe1a20af4144a42661e7a3b51e298a73536936f895a2b924057a62d`, fw2 `3f559f3f611b4759b152e55c74ad3b69c8ce7c7f73674b3397928d99f82c06bd` |
| #16 | P0 | Kea HA, NAT to WAN VIP, DNS and services (gate G6): DHCP leases via LAN CARP VIP, Kea HA both-online, outbound NAT translated to WAN CARP VIP, client reaches web/DNS (and Internet once #13 is proven); snapshot `services-ready` — **verified 2026-12-17**: pair upgraded in place to CE 2.9.2 (FW2 then FW1 via CARP maintenance; rollback snapshot `ha-working` 2.7.2 retained); `services-ready.yml`/`verify-services.yml` (PR #126) configure Kea DHCPv4 HA primary fw1/standby fw2 (TCP 8765 over SYNC), LAN pool 10.10.20.150–199 gateway/DNS 10.10.20.254, hybrid outbound NAT to WAN VIP 10.10.10.254, Unbound on LAN VIP + lo0 with `web.lab.local` → 10.10.20.10; live DHCP leases .150/.151 via LAN VIP, DNS via VIP and lab-dns returns 10.10.20.10, client HTTPS state NATed to 10.10.10.254, verify-services PASS both, verify-ha ok=16 changed=0, connectivity 26/26 PASS; snapshot `services-ready` (disk-only both VMs shut off) created and post-restart re-verified; config backup `20261217T084126Z` SHA-256 fw1 `be03cc5c5915ff7be33c457e8ff9eff4d42355bf6f577c5a795c401717efca06`, fw2 `1d14a34a1997597c36a857119a686a162cc58361be19855ac4ad0235077a158c` |
| #17 | P1† | Satellite containers + topology/equivalence instructor decision: `web`/`dns`/`client`/`syslog` (+ optional `kali`) on macvlan/`br-lan` and cloud tester on `br-cloud`; confirm KVM/container deviations D1/D2 with the instructor (§6). **Decision resolved/approved 2026-12-15** (hybrid non-VirtualBox architecture accepted); containers themselves are **deployed/verified 2026-12-17** (PR #106 six digest-pinned containers running at fixed IPs; PR #122 `wan-vip-icmp.yml` + `check-connectivity.sh`: 26/26 PASS, WAN VIP ping synced; config backup `20261217T031152Z` SHA-256 fw1 `65c938b4a4bd4df01d9e4ba96f57e3b6f5f1c150791ea0ffb3dc741979206b8a`, fw2 `b41820979778fe38248360dfb1644ca31fe58c70a5e68083e0364b5b9bfda12a`; #16 services-ready verified 2026-12-17). †Containers block client/web tests. |

### M4 — Harness & experiments — **complete 2026-12-17, E04 reinstated 2026-12-18: harness #18 verified; E01–E08 evidenced (E04 n=10, H2 supported; E08 n=25 stretch)**

| Issue | Priority | Work |
|---|---|---|
| #18 | P0 | Harness: steady-state gate (`check_steady_state.sh`), evidence collector (`collect_evidence.sh`, schema per #5), fault injector (`inject_fault.sh`) — exercised end-to-end, unaided (gate G7) — **verified 2026-12-17**: PR #121 hardened `inject_fault.sh` (dry-run/confirmation/eject-safe) + safety tests; PR #125 installed harness admin SSH key via validated ssh-keygen + phpshell/base64/local_user_set (Ed25519 + ECDSA live verified, rerun changed=0); PR #129 implemented read-only `check_steady_state.sh` (CARP roles, pfsync IDs/syncok, Kea active/8765 HA session, 20-ping LAN VIP window; 9 tests; live 17 PASS in 19.8 s); PR #130 switched E05 link faults to unprivileged libvirt `domif-setlink` (`fw1-up` starts/links up) with 12 tests; live fault smoke tests `planned-fw1`, `poweroff-fw1`+`fw1-up`, `fw1-lan/wan/sync-down`+`fw1-up` all exercised and restored to steady state; `collect_evidence.sh` validated on M2 runs; runbook `docs/en|fr/runbooks/harness.md`; `services-ready` refreshed to include SSH key (config backup `20261217T105057Z` SHA-256 fw1 `f986c2f263dc44645c90f1a6ee3a77945503cefaa7e01462447ad9b3d31777e7`, fw2 `a042890cbddaba687ffe291b9343d44b9b3f2e7c261d6b89337723d1e32094f1`). E01–E08 (#19–#26) followed: E01–E08 evidenced (E04 was de-scoped 2026-12-17 and reinstated/verified 2026-12-18) |
| #19 | P0 | E01 baseline + XMLRPC sync latency (first experiment; precondition for E02–E07) — **verified 2026-12-17**: n=5 all pass (`20261217T123100Z-e01-r01` … `20261217T123735Z-e01-r05`); alias create latency median 1.609 s (IQR 0.010, 1.592–1.740), remove 1.509 s (IQR 0.113, 1.439–1.611); CARP unchanged, pfsync Host IDs 1+2 |
| #20 | P1 | E02 planned failover (maintenance mode) — **verified 2026-12-17**: n=10 all pass (`20261217T125547Z-e02-r01` … `20261217T130314Z-e02-r10`); failover/failback ping outage median 0.000 s; FW2 takeover 1.093 s (IQR 0.412, 0.421–1.601), FW1 reclaim 1.389 s (IQR 1.335, 0.532–2.034); zero web/VIP-TCP probe failures |
| #21 | P1 | E03 unplanned failover (power-off) — **verified 2026-12-17**: n=10 all pass (`20261217T130754Z-e03-r01` … `20261217T132159Z-e03-r10`); LAN outage 2.920 s (IQR 0.364, 2.505–3.336), WAN 3.025 s (0.364, 2.503–3.336), failback 0.000 s both; FW2 takeover 3.066 s (0.475, 2.722–3.449), FW1 boot-to-MASTER 41.452 s (1.977, 40.379–47.863); demotion 0, no double-MASTER |
| #22 | P1 | E04 pfsync ablation (derived snapshot `services-ready-pfsync-off`) — **reinstated per user request 2026-12-18 and verified**: n=5 per cell (10 runs), all `outcome_matches=true`, **H2 supported** (ON ≥4/5 survival: 5/5; OFF ≥4/5 break: 5/5). ON `services-ready`, runs `20261218T002418Z-e04-r01` … `20261218T003439Z-e04-r05`: SSH 5/5 (60/60 ticks; max tick gap median 4.385 s, IQR 0.035), iperf3 5/5 (150,077,440 bytes, retransmits median 116, 97–141), FW2 matching states 10 before/10 after, LAN VIP outage median 2.712 s (IQR 0.001), FW2 takeover 2.984 s. OFF `services-ready-pfsync-off` (derived 2026-12-18 with `e04-pfsync-off.yml`; boot-verified gate `STEADY_STATE_PFSYNC=off` 17/17 PASS, rerun `changed=0`; config SHA-256 fw1 `7654247673c74e722df96f7c99b02349d067a370cba9feef46acba65a5c27784` fw2 `72796ff1af61f2bdf21cbbbf1a87e8ffa992eedf8322a3e64e54acb922221f34`, backup `20261218T002230Z`), runs (chronological) `20261218T004335Z-e04-r03` … `20261218T010013Z-e04-r02`: SSH broke 5/5 (exit 255 after 5–6 ticks), iperf3 broke 5/5 (timeout killed at 95 s, exit -9), FW2 matching states 0 before/0 after (FW1 baseline 10), LAN VIP outage median 2.921 s (IQR 0.414), FW2 takeover 3.066 s. Traffic: `lab-e04-server` 10.10.10.102 via `harness/e04-server.sh` (key-only sshd + iperf3), SSH 1 s tick loop for 60 ticks, iperf3 `-t 60 -b 20M -J` (rate cap avoids virtual-NIC saturation), FW1 powered off mid-session. Prep/evidence PRs #164 (gate/playbook/server), #165 (fix), #166 (analyzer), #167 (ON evidence), #168 (OFF evidence) |
| #23 | P1 | E05 link loss (LAN/WAN/SYNC asymmetry) — **run 2026-12-17**, 15 runs (5/cell; cell in metadata `fault`). LAN-down: FW2 MASTER both VIPs 5/5, FW1 demotion +240 5/5, LAN VIP outage 3.127 s (IQR 0.623, 2.711–3.336), WAN ping continuous (anomalies: final role snapshot valid only 2/5, transient FW1 vhid1 BACKUP/vhid2 MASTER after restore; FW1 pfsync syncok 0 in r04 for >60 s). WAN-down: **H4 not supported** (FW2 MASTER WAN vhid2 only, FW1 kept LAN vhid1 MASTER, demotion 0), WAN outage 2.712 s (0.417, 2.503–3.128), LAN continuous; the 5 failed pattern runs are valid measurements. SYNC-down: no VIP move, zero ping loss, alias absent on FW2 while SYNC down, syncok/replication restored after link up, missed alias propagated on the next FW1 save, 5/5 pattern |
| #24 | P1 | E06 Kea DHCP HA failover — **verified 2026-12-17**: 10 runs all pass (control `20261217T141337Z-e06-r01` … `20261217T141958Z-e06-r05`; fault `20261217T142134Z-e06-r01` … `20261217T143626Z-e06-r05`); control offers .150 with gateway/DNS VIP .254, server-id .252, time-to-lease 0.575 s (0.571–1.177), lease active both nodes, no duplicates; fault time from power-off 62.253 s (IQR 1.231, 61.058–63.092; consistent with Kea max-response-delay 60 s), 21–24 attempts, server-id .253, lease on FW2 during fault and converged after restart, Kea HA peers online before/after |
| #25 | P1 | E07 WAN VIP port-forward — **verified 2026-12-17**: 7 runs all pass (main `20261217T171511Z-e07-r01` … `20261217T172330Z-e07-r05`; negative controls `20261217T173216Z-e07-r06` **superseded** and `20261217T182812Z-e07-r07`); WAN CARP VIP 10.10.10.254:8080 marker verified, FW2 MASTER ~3 s, outage 3.078–3.227 s median 3.155 s, 21 requests served while FW1 off, clean 20 s after failback; negative control on physical FW1 WAN 10.10.10.11 worked before the fault and failed while FW1 off (0 successes). r07 supersedes r06 (documented snapshot `services-ready-e07`, rule rebound live, parallel 1 req/s loops): baseline 4 successes at 1.0 s interval, 21 off-window samples all failures, clean tail, VIP baseline 0; r06 retained unchanged (0 successes, 5 failures) |
| #26 | P2 | E08 timing sensitivity (advbase/skew economics) — optional/stretch, only per §4/§6. **Verified 2026-12-17: 25/25 runs valid** (`passed=True`) from boot-verified `services-ready-timingA/B/C` (steady-state PASS, pfsync syncok 1). A (base 1, skew 1/101, n=10): failover outage median 2.817 s (IQR 0.416, 2.504–3.336), FW2 takeover 3.103 s, failback 0.000 s, idle 0.967 CARP/s, 0 flaps. B (base 2, skew 1/101, n=10): outage 5.207 s (0.394, 4.375–5.832), takeover 5.541 s, heartbeat 0.500/s (half A), 0 flaps. C (base 1, skew 100/200, n=5): outage 3.336 s, takeover 3.400 s (+0.297 s vs A), 0.717/s with 1.399 s advert spacing, 0 flaps. H8 supported for A→B scaling (ratio 1.85, +2.39 s; heartbeat ratio 0.517); C slows advert spacing to 1.399 s but moves takeover only ~+0.30 s and outage ~+0.52 s vs A, so the skew claim holds only within that margin |

### M5 — Report, video & defense

| Issue | Priority | Work |
|---|---|---|
| #27 | P0 (M5) | Final report written **from evidence** in `results/raw/` (names/matricules completed, deviations D1/D2 and threats to validity stated), 3-minute video, instructor sign-off on equivalence deviations and submission. **Status 2026-12-17: pending** (report, video and sign-off not yet delivered) |

## 4. Ordering / sequencing rules (“fix what’s wrong first”)

- **No experiments until M3 configuration is done — and G1/G2/G6 evidence is
  complete.** M0/M1 implementation is complete (2026-12-15; M2 verified
  2026-12-16), M3 is complete and verified on 2026-12-17 (#15/#17/#16,
  `services-ready`, CE 2.9.2). The M4 harness (#18: steady-state gate,
  evidence collector, fault injector, non-interactive SSH) is verified
  2026-12-17 and E01–E08 have since run on it. An experiment run on
  ephemeral host state cannot be repeated, so it would not be evidence.
- **Critical path:** `M0 → M1 → M2 → M3 (all done/verified 2026-12-17) →
  M4 → M5`. Internet-dependent claims, Kea HA/DNS/WAN-VIP NAT are unblocked;
  the M4 harness (#18) is verified 2026-12-17 and E01–E08 are evidenced
  (E04 reinstated and verified 2026-12-18).
- **E01 before E02–E07.** E01 (#19) is the baseline/XMLRPC proof that steady
  state and sync work; every later experiment restores from the state E01
  validates. Within M4, run in numeric order unless an issue records a
  justified deviation.
- **E08 only if E01–E07 are complete or explicitly de-scoped.** E01–E03 and
  E05–E07 were evidenced and E04 was de-scoped at the time (2026-12-17;
  reinstated and verified 2026-12-18) before E08 started, so E08 (#26) ran as
  the stretch timing study to completion (25/25 valid) and never displaced
  the report.
- **M3 #15/#16/#17 precede #19.** E01/E02+ need working HA (G3–G5) and the
  services-ready state (G6); #15/#17 are verified (2026-12-16/17), #16 is
  verified with `services-ready` (2026-12-17), so those preconditions are
  met. The M4 #18 harness is verified 2026-12-17 and E01–E08 are
  evidenced.
- **Containers (#17) and services (#16) are live (verified 2026-12-17).**
  Six digest-pinned containers run at fixed IPs with 26/26 connectivity;
  Kea DHCP HA, DNS via LAN VIP and outbound NAT to the WAN VIP are verified;
  E06/E07 and all client/web/cloud tests are unblocked with the verified M4
  harness.
- **M2 #13 is needed for Internet/apt/pkg and DNS claims, not strictly for
  core E02/E03.** Planned/unplanned CARP failover on the internal segments
  does not require external reachability; NAT-to-WAN-VIP-to-Internet and
  package-install claims do.
- **Snapshots gate promotion:** `fw1-clean`/`fw2-clean`/`fw-clean` (M1,
  **now present on both domains**) → `ha-working` (M3/#15, 2.7.2 rollback,
  present 2026-12-16) → `services-ready` (M3/#16, **present on both domains
  2026-12-17, 2.9.2 reference for M4 runs**) → per-experiment derived
  snapshots (`services-ready-pfsync-off` for E04, created 2026-12-18;
  `services-ready-e07`, `services-ready-e07-phys`,
  `services-ready-timingA/B/C` for E07/E08). Never overwrite a snapshot in
  place; derive a new one.

## 5. Build gates G0–G7

Gates are as defined in `docs/en/01-research-protocol.md`; the table adds the
remediation issue(s) that close each gate and the evidence required — a gate
is passed only with that evidence linked from its issue/PR.

| Gate | Criterion (protocol) | Closing issue(s) | Evidence required |
|---|---|---|---|
| G0 host | KVM/libvirt present; inventory recorded; disk headroom re-checked | #2, #8, #10 | Verified 2026-12-15 inventory (this repo); `virsh -c qemu:///system list --all` showing `fw1`/`fw2` defined; disk figures showing headroom |
| G1 bridges | `br-lan`/`br-sync`/`br-cloud` + shims persist; throwaway container reachable on LAN and cloud | #9, #11, #12 | Version-controlled network config in repo (done in M1: NM profiles `lab-*` autoconnect + sysctl persisted, verified with VMs off / fw1 test start); **live reboot persistence verified 2026-12-16** (`ip -br link`/`ip addr`, `ip_forward=1`, `pfsense-ha-lab-nat.service` auto-started; see `results/raw/20261216T133414Z-m2-r01/reboot-persistence.txt`); container reachability verified 2026-12-17 (`infra/docker/check-connectivity.sh`: 26/26 PASS incl. client→lan-shim and cloud-tester→cloud-shim; DHCP/DNS via VIP verified by #16 services-ready 2026-12-17) |
| G2 golden FW1/FW2 | Fresh installs, identical interface order, SYNC pings both ways | #7, #10, #11 | Rebuild record (#7); snapshots `fw1-clean`, `fw2-clean`, `fw-clean` listed by `virsh snapshot-list` (**done 2026-12-15**, golden verify 10 PASS / 0 FAIL / 0 SKIP); SYNC ping both ways; config SHA-256 recorded (never `config.xml` in git; backups outside repo, `…/backups/20261215T102415Z`, `SHA256SUMS` verified) |
| G3 pfsync | Both Filter Host IDs in state-sync status on both nodes | #15 | **Verified 2026-12-16**: `pfctl -sc` on both nodes shows Creator IDs `1` and `2` only (no old random IDs); `pfsync0` UP/RUNNING `syncdev: vtnet2`, crossed `syncpeer`, `syncok=1`; SYNC pings both ways |
| G4 XMLRPC | Alias created on FW1 appears on FW2 | #15, proven by #19 | **Verified 2026-12-16**: FW1-only sync target (password masked); probe alias `HA_SYNC_PROBE_M3` appeared on FW2 in 3.753 s (rerun 3.5 s, limit 10 s), removed/absent both; FW2 has no target/credentials; the E01 poll log was delivered 2026-12-17 (n=5 alias create/remove rounds) |
| G5 CARP | FW1 MASTER / FW2 BACKUP for both VIPs; no INIT, no double-MASTER | #15 | **Verified 2026-12-16**: FW1 MASTER / FW2 BACKUP on LAN VHID1 10.10.20.254 and WAN VHID2 10.10.10.254 (advskew 1 vs 101), `carp.allow=1`, `demotion=0`, `preempt=1`; `verify-ha.yml` `ok=16 changed=0 failed=0` on both; snapshot `ha-working` exists |
| G6 services | Lease via VIP; Kea HA online; NAT via WAN VIP; client reaches Internet + web | #16, #13, #17 | **Verified 2026-12-17 on CE 2.9.2**: DHCP lease 10.10.20.150/.151 via LAN VIP from 10.10.20.252 (gateway/DNS 10.10.20.254, 7200 s); Kea DHCPv4 active on both nodes with TCP 8765 listeners and established HA session 172.16.20.1↔.2; `verify-services.yml` PASS; NAT rule `nat on vtnet0 inet from 10.10.20.0/24 to any -> 10.10.10.254` with client HTTPS state `10.10.10.254 (10.10.20.100) -> 104.20.23.154:443`; DNS `web.lab.local` → 10.10.20.10 via VIP and lab-dns; snapshot `services-ready` created |
| G7 harness | E01 executes unaided end-to-end | #18, #19 | **Passed 2026-12-17**: `check_steady_state.sh` live PASS (17 checks, 19.8 s; 9 tests), `inject_fault.sh` dry-run/confirmation/libvirt fault smoke tests (planned, poweroff, LAN/WAN/SYNC + restore; 12+ safety tests), non-interactive SSH keys (Ed25519+ECDSA), `collect_evidence.sh` schema/append-only validated on M2 runs; E01 executed unaided end-to-end (n=5, `results/raw/20261217T123100Z-e01-r01` … `20261217T123735Z-e01-r05`, steady-state gate 17/17 each run, median/IQR reported) |

## 6. Open decisions / blockers (for the user / instructor)

1. **Instructor confirmation of KVM/container equivalence deviations (#17) —
   resolved/approved 2026-12-15.** Deviations D1 (KVM instead of VirtualBox)
   and D2 (dnsmasq container instead of AD/DNS VM), plus container satellites
   generally (`docs/en/04-equivalence-matrix.md`), were confirmed with the
   instructor on 2026-12-15 as acceptable for Subject 8: the hybrid
   architecture (KVM/libvirt pfSense VMs + containerized satellite services
   instead of literal VirtualBox/Windows/AD/Elastic VMs) is accepted. The
   *equivalence claim* is therefore closed on that basis; building the
   satellite containers themselves was completed and verified under #17
   (2026-12-17).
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
   `syslog` container (partial fidelity, per matrix). **E08 resolved by
   execution 2026-12-17**: it ran as the P2 stretch study (25/25 valid runs,
   see #26); the Elastic question remains as documented.
4. **Report language and video plan (#27).** Which language(s) the final
   report is submitted in (EN, FR, or bilingual), who appears in the 3-minute
   video, and how names/matricules and instructor sign-off are recorded.
   The report skeleton exists bilingually (`report/main.en.md` /
   `report/main.fr.md`); the decision fixes the submission artefact, not the
   evidence.

## 7. Definition of done, per milestone

- **M0 done when:** #3 templates/protection are live (`main` PR-only),
  #4 CI is required and green on a test PR, #5 evidence policy is merged,
  #2/#7/#8 are merged (truthful README/inventory, as-built install record,
  drift audit closed or dated), and `make check` passes on `main`.
  **M0 is marked complete 2026-12-15.**
- **M1 implemented/live-verified (2026-12-15; #9–#12 closed):** persistent
  NetworkManager profiles/sysctl are applied from version-controlled config
  (#9/#11/#12, scoped bootstrap executed), FW1/FW2 were verified (10 PASS /
  0 FAIL / 0 SKIP) and golden snapshots `fw1-clean`/`fw2-clean`/`fw-clean`
  plus outside-repo config backups exist (#10), VMs left shut off, SYNC
  pinging both ways evidenced in the golden run (G2). **Reboot persistence
  verified 2026-12-16** (profiles/shims, `ip_forward`, NAT service);
  **G1 container reachability verified 2026-12-17** (`check-connectivity.sh`
  26/26 PASS; DNS via VIP remains #16).
- **M2 done when:** #13 path is proven with `tcpdump`/`conntrack` captures
  attached to the issue and the fix persisted in repo (no zero-reply mystery
  remains unexplained), and #14 Ansible/`pfsensible.core` prerequisites run
  reproducibly against both guests.
  **M2 verified 2026-12-16:** #13 path proven (evidence
  `results/raw/20261216T133414Z-m2-r01/`) with the fix persisted, and #14
  ran read-only on both guests (`changed=0`).
- **M3 done when:** G3–G5 are evidenced and `ha-working` exists (#15,
  **verified 2026-12-16**), G6 is evidenced and `services-ready` exists
  (#16, **verified 2026-12-17**), satellite containers run at their fixed
  IPs (#17, verified 2026-12-17, matrix 26/26 PASS), and the instructor
  decision in §6.1 is recorded (accepted, or VMs added back). **M3 is
  complete and verified 2026-12-17; M4 #18 harness is verified 2026-12-17;
  M4 experiments E01–E08 are evidenced (E04 reinstated 2026-12-18), so M4
  is complete.**
- **M4 done when:** #18 harness passes G7 unaided; E01 (#19) meets its pass
  criteria at n=5; E02–E07 (#20–#25) each have their repetitions in
  `results/raw/<run-id>/` with median/IQR/min/max reported; E08 (#26) is
  either evidenced or formally de-scoped in its issue.
  **M4 complete 2026-12-17, E04 closed 2026-12-18:** G7 passed; E01–E08
  evidenced (E04 n=10, H2 supported; E08 25/25, H8 supported with the
  profile-C margin caveat). M5 (#27 report, video, sign-off) remains pending.
- **M5 done when:** #27 report (from evidence, names/matricules, deviations
  and limitations stated) and the 3-minute video are submitted, and
  instructor sign-off is recorded against #17/#27.

## 8. Cross-references

- Research protocol and gates G0–G7: [`docs/en/01-research-protocol.md`](01-research-protocol.md)
- M4 harness (steady-state gate, fault injection, evidence): [`docs/en/runbooks/harness.md`](runbooks/harness.md)
- Address plan: [`docs/en/02-address-plan.md`](02-address-plan.md)
- Equivalence matrix (deviations D1/D2): [`docs/en/04-equivalence-matrix.md`](04-equivalence-matrix.md)
- Host inventory (verified 2026-12-15): [`docs/en/00-host-inventory.md`](00-host-inventory.md)
- Evidence policy: [`docs/en/06-evidence-policy.md`](06-evidence-policy.md) (#5)
- CodeRabbit review: [`docs/en/07-coderabbit.md`](07-coderabbit.md)
- Experiments E01–E08: `experiments/E0X/README.en.md`
