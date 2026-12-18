# Video script — Subject 8 pfSense HA lab (EN)

3-minute commented video for the final submission. This file is the script and
storyboard only; the team records the video later. French twin:
[`docs/fr/runbooks/video-script.md`](../../fr/runbooks/video-script.md).

| Field | Value |
|---|---|
| Title | Subject 8 — pfSense high availability: measurable failover with CARP, pfsync and VIPs |
| Length | 3 min max; this script times 2:55 (175 s), leaving 5 s margin |
| Audience | Instructor and classmates; assumes basic firewall, NAT and DHCP vocabulary |
| Team (name — matricule) | [Member name(s) — matricule(s)] |
| Video URL | [TODO: URL] |
| Recording date | [TODO: YYYY-MM-DD] |
| Language | English narration (subtitles EN) |
| Evidence base | `report/main.en.md` §5, `results/raw/<run-id>/`, `report/figures/` |

## Timeline (175 s)

| # | Timecode | Duration | Segment |
|---|---|---|---|
| 1 | 0:00–0:18 | 18 s | Problem and research question |
| 2 | 0:18–0:36 | 18 s | Architecture and address plan |
| 3 | 0:36–1:02 | 26 s | Harness and evidence discipline; E01 baseline |
| 4 | 1:02–1:28 | 26 s | Planned vs unplanned failover (E02/E03) |
| 5 | 1:28–1:45 | 17 s | Stateful failover: pfsync ablation (E04) |
| 6 | 1:45–2:06 | 21 s | Failure-location asymmetry (E05) |
| 7 | 2:06–2:28 | 22 s | DHCP HA (E06) and WAN-VIP port forwarding (E07) |
| 8 | 2:28–2:43 | 15 s | CARP timing sensitivity (E08) |
| 9 | 2:43–2:55 | 12 s | Conclusion and limitations |

## 1 · 0:00–0:18 (18 s) — Problem and research question

**On screen:** title card: course, Subject 8, team placeholder, lab name. Then
the research question quoted from `report/main.en.md` §1.2.

**Narration (spoken):**

> A single firewall is a single point of failure. Our question: can a two-node
> pfSense cluster on one modest KVM host deliver stateful, measurable failover
> under planned maintenance, power loss, and single-link failures? This is our
> Subject 8 lab. We built it, measured it, and documented every run.

**Optional live command:** none.

## 2 · 0:18–0:36 (18 s) — Architecture and address plan

**On screen:** §4.1 topology and §4.2 address-plan tables from
`report/main.en.md`; highlight the two VIPs and the isolated SYNC bridge.

**Narration (spoken):**

> Two pfSense nodes, FW1 and FW2, on three bridges: cloud, LAN, and an isolated
> SYNC link. LAN CARP VIP 10.10.20.254, VHID 1, is gateway and DNS; WAN VIP
> 10.10.10.254, VHID 2, carries outbound NAT. pfsync replicates state over
> SYNC, XMLRPC replicates configuration, and Kea DHCP HA runs over TCP 8765.

**Optional live command:** none; show the report tables.

## 3 · 0:36–1:02 (26 s) — Harness and evidence discipline; E01 baseline

**On screen:** terminal with the steady-state gate, then one run directory,
then `report/figures/e01_sync_latency.png`.

**Narration (spoken):**

> Every run starts from a restored snapshot and a read-only steady-state gate:
> seventeen checks on CARP roles, pfsync peers, Kea HA, and a clean ping
> window. Faults are single-variable; evidence is append-only with per-run
> metadata and SHA-256 hashes, so every number traces to an immutable run
> directory. E01 baseline: XMLRPC alias sync median 1.609 s create, 1.509 s
> remove, n=5, under the 10 s limit.

**Optional live command (read-only):**

```bash
harness/check_steady_state.sh
ls results/raw/20261217T123100Z-e01-r01/
cat results/raw/20261217T123100Z-e01-r01/run-summary.txt
```

## 4 · 1:02–1:28 (26 s) — Planned vs unplanned failover (E02/E03)

**On screen:** `report/figures/e02_failover_outage.png`, then
`report/figures/e03_failover_outage.png`; lower third with the run-id ranges
`20261217T125547Z-e02-r01 … 20261217T130314Z-e02-r10` and
`20261217T130754Z-e03-r01 … 20261217T132159Z-e03-r10`.

**Narration (spoken):**

> Planned versus unplanned matters. E02, CARP maintenance: zero ping loss at
> 0.2 s sampling, 1.093 s median takeover, ten out of ten runs. E03, power-off:
> LAN VIP outage median 2.920 s, WAN 3.025 s, because the backup must miss
> advertisements; failback lost no ping. Takeover was 3.066 s, and FW1 took
> 41.452 s from boot to MASTER: reboot cost, not data-plane outage. H1 holds.

**Optional live command (read-only):**

```bash
python3 tools/analyze_results.py --raw-dir results/raw --out-dir /tmp/figures
```

## 5 · 1:28–1:45 (17 s) — Stateful failover: pfsync ablation (E04)

**On screen:** ON/OFF `run-summary.txt` or a `state-table.txt` excerpt (no E04
figure is committed yet); lower third with ON
`20261218T002418Z-e04-r01 … -r05` and OFF `20261218T004335Z-e04-r03 … -r05`,
`20261218T005659Z-e04-r01 … -r02`.

**Narration (spoken):**

> E04 ablates pfsync. On: SSH and a 60 s iperf3 stream survived power-off five
> out of five, with ten matching states on FW2. Off: both broke five out of
> five, zero states. The VIP still moved, so pfsync is what preserves sessions.

**Optional live command (read-only):**

```bash
cat results/raw/20261218T002418Z-e04-r01/run-summary.txt   # pfsync ON
cat results/raw/20261218T004335Z-e04-r03/run-summary.txt   # pfsync OFF
```

## 6 · 1:45–2:06 (21 s) — Failure-location asymmetry (E05)

**On screen:** `report/figures/e05_link_loss.png`; lower third with the three
cells and run IDs (`20261217T132500Z-e05-r01 … -r05` LAN,
`20261217T133741Z-e05-r01 … -r05` WAN, `20261217T135236Z-e05-r01 … -r05` SYNC).

**Narration (spoken):**

> E05 pulls one link at a time. LAN-down: both VIPs move, demotion 240, 3.127 s
> outage. WAN-down: only the WAN VIP moves, demotion 0, 2.712 s outage, so H4's
> "all VIPs follow" is falsified for WAN. SYNC-down: no VIP move, replication
> frozen, resynced on the next save; one run left syncok at 0 until snapshot
> restore.

**Optional live command (read-only):**

```bash
cat results/raw/20261217T133741Z-e05-r01/run-summary.txt   # WAN-down
cat results/raw/20261217T135236Z-e05-r01/run-summary.txt   # SYNC-down
```

## 7 · 2:06–2:28 (22 s) — DHCP HA (E06) and WAN-VIP port forwarding (E07)

**On screen:** committed figures `report/figures/e06_dhcp_failover.png` and
`report/figures/e07_wan_vip_forward.png`, or the `run-summary.txt` files.
Lower third: `20261217T141337Z-e06-r01 … -r05`
(control), `20261217T142134Z-e06-r01 … -r05` (fault),
`20261217T171511Z-e07-r01 … -r05` (VIP), `20261217T173216Z-e07-r06` and
`20261217T182812Z-e07-r07` (negative control; r07 from a documented snapshot,
1 s cadence, supersedes r06).

**Narration (spoken):**

> With FW1 up, Kea granted a lease in 0.575 s; with FW1 off, partner-down
> dominated at 62.253 s, 61.058 to 63.092 s, matching the 60 s
> max-response-delay, and FW2 served a VIP lease. E07: the VIP URL survived
> failover with a 3.155 s median HTTP outage; bound to the physical WAN IP,
> the superseding control (r07) failed all 21 off-window requests while FW1
> was off.

**Optional live command (read-only):**

```bash
cat results/raw/20261217T142134Z-e06-r01/run-summary.txt
cat results/raw/20261217T171511Z-e07-r01/run-summary.txt
cat results/raw/20261217T182812Z-e07-r07/run-summary.txt
```

## 8 · 2:28–2:43 (15 s) — CARP timing sensitivity (E08)

**On screen:** committed figure `report/figures/e08_carp_timing.png`; lower third:
profiles A/B/C, n=10/10/5, `20261217T174409Z-e08-r01 …`,
`20261217T180140Z-e08-r01 …`, `20261217T181954Z-e08-r01 …`.

**Narration (spoken):**

> E08 varies CARP knobs. A, advbase 1: 2.817 s. B, advbase 2: 5.207 s, times
> 1.85, heartbeats halving 0.967 to 0.500 per second. C, skew 100: 3.336 s,
> takeover 3.400 s, advert spacing 1.399 s.

**Optional live command (read-only):**

```bash
python3 tools/analyze_results.py --raw-dir results/raw --out-dir /tmp/figures --experiment E08
```

## 9 · 2:43–2:55 (12 s) — Conclusion and limitations

**On screen:** closing card with the report URL, team placeholder, and the
words "H1 supported · H2 supported · H4 partial".

**Narration (spoken):**

> H1 supported, H2 supported: pfsync preserved sessions across failover, CARP
> alone did not. H4 partial. Limits: one host, 0.2 s granularity, container
> satellites. Every number traces to results/raw.

**Optional live command:** none.

## Recording checklist

- **3-minute cap:** the script ends at 2:55; rehearse with a timer. If over,
  cut a sentence, never a number or a run ID.
- **Figures:** show the committed report figures in `report/figures/`
  (`e01`–`e08`); E04 has no committed figure yet, so show its ON/OFF
  `run-summary.txt` (or generate `e04_pfsync_ablation.png` with the analyzer);
  do not redraw numbers by hand.
- **Evidence run IDs on screen:** put the run-id ranges in a lower third for
  each experiment; the spoken numbers must match `report/main.en.md` §5.
- **No secrets:** never show `config.xml`, console or SSH passwords, private
  keys, or tokens; hashes in `metadata.json` are fine.
- **Subtitles/language:** English narration with EN subtitles; the FR twin is
  recorded or subtitled in French with the same screen cues and the same
  numbers (French report uses comma decimals).
- **Link the video:** fill `Video (3 min max)` in the metadata table of
  `report/main.en.md` and `report/main.fr.md` with the final URL.
- **Placeholders to fill before recording:** member names/matricules, recording
  date, video URL, instructor sign-off.
