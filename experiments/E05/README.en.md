# E05 — Failure location: LAN vs WAN vs SYNC link loss

Status: **protocolised, not yet run**.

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
