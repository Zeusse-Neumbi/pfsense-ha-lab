# Runbook — Manual failover / failback

## Planned failover (maintenance mode)

1. On FW1 GUI: `Status > CARP (failover)` → **Enter Persistent CARP
   Maintenance Mode**. FW2 (skew ≈101) becomes MASTER within ~1–3 s.
2. Verify: `Status > CARP` on FW2 shows MASTER for LAN@1 and WAN@2; clients
   keep working through `10.10.20.254`.
3. Work on FW1. When done: **Leave Persistent CARP Maintenance Mode** —
   FW1 preempts back to MASTER (default behaviour).

Never put both nodes in maintenance mode at once (both advertise skew 254 —
unpredictable). Temporary Disable CARP is the other switch on the same page;
it is not retained across reboots, maintenance mode is.

## Unplanned failover

```bash
virsh -c qemu:///system destroy fw1     # simulated power loss (experiments E03/E04)
virsh -c qemu:///system start fw1       # failback: FW1 preempts to MASTER
```

Watch continuous pings from the client container throughout. If FW1 returns
as BACKUP instead of MASTER, check `sysctl net.inet.carp.demotion` on FW1
(non-zero = self-demoted due to a down interface; fix the cause first, then
use *Reset CARP Demotion Status* only if it is stuck).
