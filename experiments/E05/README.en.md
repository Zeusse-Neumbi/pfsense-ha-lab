# E05 — Failure location: LAN vs WAN vs SYNC link loss

Status: **run 2026-12-17** (15 runs, 5 per cell; the cell is in the metadata `fault` field). LAN-down: FW2 MASTER both VIPs 5/5, FW1 demotion +240 5/5, LAN VIP outage median 3.127 s (IQR 0.623, 2.711–3.336), WAN ping continuous; anomalies: final role snapshot valid only 2/5 (transient FW1 vhid1 BACKUP/vhid2 MASTER after restore) and FW1 pfsync syncok dropped to 0 in r04 (>60 s until the next snapshot restore). WAN-down: **H4 not supported** — FW2 became MASTER only for WAN vhid2 while FW1 kept LAN vhid1 MASTER (demotion 0); WAN outage 2.712 s (IQR 0.417, 2.503–3.128), LAN continuous; the 5 runs with hypothesis_pattern=false/passed=false are valid measurements falsifying H4, not harness failures. SYNC-down: no VIP move, zero ping loss, an alias created on FW1 stayed absent on FW2 while SYNC was down, pfsync syncok and replication were restored after link-up, and the missed alias propagated on the next FW1 save; 5/5 pattern pass. Evidence: LAN-down `20261217T132500Z-e05-r01` … `20261217T133500Z-e05-r05`, WAN-down `20261217T133741Z-e05-r01` … `20261217T134714Z-e05-r05`, SYNC-down `20261217T135236Z-e05-r01` … `20261217T140250Z-e05-r05`.

## Question
When only one link of FW1 fails, what moves, what demotes, and what silently
goes stale? (This is the split-brain / stale-backup experiment.)

## Hypothesis
H4: LAN-down or WAN-down on FW1 demotes FW1 (demotion +240) so **all** its
VIPs move to FW2. SYNC-down moves nothing: VIPs stay put, but pfsync and
XMLRPC stop — FW2 becomes a stale backup while still showing BACKUP.

## Variables
- Independent: which FW1 tap goes down (`fw1-lan-down` / `fw1-wan-down` /
  `fw1-sync-down` via `ip link set`), then back up.
- Controlled: snapshot `services-ready`, ADVBASE 1, ping both VIPs throughout.
- Dependent: per-VIP MASTER/BACKUP outcome, demotion sysctl, ping continuity
  per segment, config-sync behaviour after SYNC recovery (does a missed
  change resync automatically on next FW1 save?).

> Note: the implemented harness uses libvirt `virsh domif-setlink`
> instead of `ip link set` (see `docs/en/runbooks/harness.md`).

## Procedure (summary, per cell)
1. Steady state; pings to LAN VIP + WAN VIP running.
2. Inject the cell's link-down for 30 s; record states at 5 s intervals.
3. Link up; record recovery (states, demotion back to 0, sync resumption).
4. During SYNC-down cell: make a test alias change on FW1, observe FW2.

## Repetitions / pass criteria
n=5 per cell. Pass: H4 pattern observed (LAN/WAN = full demotion;
SYNC = no VIP move + frozen replication). Any double-MASTER is a headline
finding with pcap evidence (`tcpdump proto 112` on `br-lan`/`br-cloud`).

## Artifacts
metadata.json (cell in `fault` field), state timelines, demotion values,
pcaps for anomalous runs, alias-sync observations.
