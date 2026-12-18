#!/usr/bin/env python3
"""Offline analysis and figures for experiment evidence runs.

Reads ``results/raw/<run-id>/`` read-only, groups runs by ``experiment_id``
and writes ``summary.json``, ``summary.md`` plus one PNG figure per
experiment. To support a new experiment, add a parser to
``EXPERIMENT_PARSERS`` (and metrics/artifacts/plot metadata below). Runs
without a parser and partial runs (missing required artifacts) are skipped
with a warning and their artifacts are never read.
"""
import argparse
import json
import re
import statistics
import sys
from collections import Counter
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RAW_DIR = ROOT / "results" / "raw"
DEFAULT_OUT_DIR = ROOT / "report" / "figures"
KV_RE = re.compile(r'([A-Za-z0-9_]+)=("[^"]*"|\S+)')
# (value key, table label, unit)
METRICS = {
    "E01": (("create_latency_s", "Alias create latency", "s"),
            ("remove_latency_s", "Alias remove latency", "s")),
    "E02": (("failover_outage_s", "Failover ping outage", "s"),
            ("failback_outage_s", "Failback ping outage", "s"),
            ("fw2_takeover_s", "FW2 takeover after trigger", "s"),
            ("fw1_reclaim_s", "FW1 reclaim after trigger", "s")),
    "E03": (("lan_failover_outage_s", "LAN failover outage", "s"),
            ("lan_failback_outage_s", "LAN failback outage", "s"),
            ("wan_failover_outage_s", "WAN failover outage", "s"),
            ("wan_failback_outage_s", "WAN failback outage", "s"),
            ("fw2_takeover_after_trigger_s", "FW2 takeover after trigger", "s"),
            ("fw1_boot_to_master_s", "FW1 boot to MASTER", "s")),
    "E04": (("lan_outage_s", "LAN VIP outage", "s"),
            ("fw2_master_after_trigger_s", "FW2 takeover after trigger", "s"),
            ("fw2_matching_states_before", "FW2 matching states before", ""),
            ("fw2_matching_states_failover", "FW2 matching states after failover", ""),
            ("iperf_bytes", "iperf bytes received", ""),
            ("iperf_retransmits", "iperf retransmits", ""),
            ("ssh_ticks", "SSH ticks received", ""),
            ("ssh_max_gap_s", "SSH max tick gap", "s")),
    "E05": (("lan_down_outage_s", "LAN down outage", "s"),
            ("wan_down_outage_s", "WAN down outage", "s"),
            ("lan_recover_outage_s", "LAN recover outage", "s"),
            ("wan_recover_outage_s", "WAN recover outage", "s"),
            ("fw1_demotion_max", "FW1 max demotion", "")),
    "E06": (("time_to_lease_s", "Time to lease", "s"),
            ("probe_attempts", "Probe attempts", "")),
    "E07": (("outage_failover_s", "VIP failover outage", "s"),
            ("failures_during_fw1_off", "Failures while FW1 off", ""),
            ("successes_during_fw1_off", "Successes while FW1 off", ""),
            ("physical_url_off_success", "Negative: physical successes off", ""),
            ("physical_url_off_failures", "Negative: physical failures off", "")),
    "E08": (("failover_outage_s", "Failover outage", "s"),
            ("failback_outage_s", "Failback outage", "s"),
            ("fw2_takeover_after_trigger_s", "FW2 takeover after trigger", "s"),
            ("fw1_boot_to_master_s", "FW1 boot to MASTER", "s"),
            ("rate_per_s", "CARP heartbeat rate", "/s")),
}
# Boolean fields parsed into 0/1 values: (key, table label, anomalous value).
# ``None`` means the flag is reported but never treated as an anomaly.
FLAGS = {
    "E03": (("final_roles_valid", "Final roles valid", False),
            ("double_master_final", "Double MASTER at end", True),
            ("passed", "Run passed", False)),
    "E04": (("ssh_survived", "SSH survived", None),
            ("iperf_survived", "iperf survived", None),
            ("outcome_matches", "Outcome matches expectation", False),
            ("passed", "Run passed", False)),
    "E05": (("fw2_master_both_during", "FW2 MASTER both", None),
            ("fw1_master_during", "FW1 MASTER during", None),
            ("final_roles_valid", "Final roles valid", None),
            ("hypothesis_pattern", "Hypothesis pattern", False),
            ("passed", "Run passed", False)),
    "E06": (("probe_success", "Probe success", False),
            ("options_vip", "Options via VIP", False),
            ("lease_present_fw1", "Lease on FW1", None),
            ("lease_present_fw2", "Lease on FW2", False),
            ("lease_on_fw2_during_fault", "Lease on FW2 during fault", False),
            ("lease_converged_after_restart", "Lease converged", False),
            ("peers_online_before", "Kea peers before", False),
            ("peers_online_after", "Kea peers after", False),
            ("final_roles_valid", "Final roles valid", False),
            ("passed", "Run passed", False)),
    "E07": (("tail_clean", "Tail clean", False),
            ("marker_ok", "Marker stable", False),
            ("physical_url_baseline_ok", "Negative baseline", False),
            ("negative_expected_break", "Negative breaks as expected", False),
            ("passed", "Run passed", False)),
    "E08": (("final_roles_valid", "Final roles valid", False),
            ("passed", "Run passed", False)),
}
# Experiments whose runs are grouped (per cell/profile/mode).
GROUP_FIELD = {"E04": "cell", "E05": "cell", "E06": "cell", "E07": "mode",
               "E08": "profile"}
GROUP_DEFAULT = {"E07": "main"}
# Alternate summary keys normalised to one canonical value key.
RENAMES = {
    "E06": (("time_to_lease_from_poweroff_s", "time_to_lease_s"),
            ("offer", "offered_ip")),
}
# String fields kept verbatim (per run and in the markdown value line).
TEXT_FIELDS = {
    "E04": ("cell", "snapshot", "outcome"),
    "E05": ("cell", "alias_obs", "resync_obs"),
    "E06": ("cell", "offered_ip", "router", "dns", "serverid"),
    "E07": ("mode", "url"),
    "E08": ("profile",),
}
# A run missing one of these is partial: skip it without reading further.
REQUIRED_ARTIFACTS = {
    "E01": ("alias-sync.txt", "run-summary.txt"),
    "E02": ("run-summary.txt", "transitions.txt", "probes.txt"),
    "E03": ("run-summary.txt",),
    "E04": ("run-summary.txt", "ssh-session.txt", "iperf3.txt",
            "state-table.txt"),
    "E05": ("run-summary.txt",),
    "E06": ("run-summary.txt",),
    "E07": ("run-summary.txt",),
    "E08": ("run-summary.txt",),
}


@dataclass
class RunRecord:
    run_id: str
    passed: bool | None
    values: dict[str, float] = field(default_factory=dict)
    anomalies: list[str] = field(default_factory=list)
    group: str | None = None
    fields: dict[str, str] = field(default_factory=dict)


@dataclass
class Report:
    experiment_id: str
    runs: list[RunRecord] = field(default_factory=list)

    def values(self, key: str) -> list[float]:
        return [r.values[key] for r in self.runs if key in r.values]

    def anomalies(self) -> list[str]:
        return [f"{r.run_id}: {a}" for r in self.runs for a in r.anomalies]

    def groups(self) -> dict[str, list[RunRecord]]:
        grouped: dict[str, list[RunRecord]] = {}
        for run in self.runs:
            grouped.setdefault(run.group or "all", []).append(run)
        return dict(sorted(grouped.items()))


def parse_kv(line: str) -> dict[str, str]:
    """Return the ``key=value`` pairs of one log line (first value wins)."""
    pairs: dict[str, str] = {}
    for match in KV_RE.finditer(line):
        pairs.setdefault(match.group(1), match.group(2).strip('"'))
    return pairs


def read_artifact(run_dir: Path, name: str) -> str:
    try:
        return (run_dir / name).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def artifact_fields(run_dir: Path, name: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in read_artifact(run_dir, name).splitlines():
        fields.update(parse_kv(line))
    return fields


def summary_fields(run_dir: Path) -> dict[str, str]:
    return artifact_fields(run_dir, "run-summary.txt")


def json_lines(text: str) -> dict[str, dict]:
    """Parse ``name={json object}`` lines (values may contain spaces)."""
    pairs: dict[str, dict] = {}
    for line in text.splitlines():
        key, sep, raw = line.partition("=")
        try:
            value = json.loads(raw) if sep else None
        except json.JSONDecodeError:
            value = None
        if isinstance(value, dict):
            pairs[key.strip()] = value
    return pairs


def to_float(raw: str | None) -> float | None:
    try:
        return float(raw) if raw is not None else None
    except ValueError:
        return None


def to_bool(raw: str | None) -> bool | None:
    if raw is None:
        return None
    return {"true": True, "yes": True, "1": True,
            "false": False, "no": False, "0": False}.get(raw.lower())


def record(values: dict[str, float], anomalies: list[str], key: str,
           raw: str | None, context: str) -> None:
    value = to_float(raw)
    if value is None:
        anomalies.append(f"{context}: missing or invalid {key}")
    else:
        values[key] = value


def parse_e01(run_dir: Path) -> RunRecord:
    """Alias sync latency and pass/fail from alias-sync.txt."""
    anomalies: list[str] = []
    values: dict[str, float] = {}
    flags: dict[str, bool | None] = {}
    for line in read_artifact(run_dir, "alias-sync.txt").splitlines():
        for action in ("create", "remove"):
            if line.startswith(f"{action}_result "):
                fields = parse_kv(line)
                flags[action] = to_bool(fields.get("ok"))
                record(values, anomalies, f"{action}_latency_s",
                       fields.get("latency_s"), f"alias-sync {action}_result")
    summary = summary_fields(run_dir)
    for action in ("create", "remove"):
        if flags.get(action) is None:
            flags[action] = to_bool(summary.get(f"{action}_ok"))
        if flags[action] is not True:
            anomalies.append(f"{action} did not pass (ok={flags[action]})")
    passed = flags["create"] is True and flags["remove"] is True
    return RunRecord(run_dir.name, passed, values, anomalies)


def cross_check(values: dict[str, float], anomalies: list[str], key: str,
                other: float | None, source: str) -> None:
    if other is not None and key in values and abs(values[key] - other) > 1e-3:
        anomalies.append(f"{key} mismatch vs {source}")


def parse_e02(run_dir: Path) -> RunRecord:
    """Outages, CARP transitions and probe failures for planned failover."""
    anomalies: list[str] = []
    values: dict[str, float] = {}
    summary = summary_fields(run_dir)
    for line in read_artifact(run_dir, "run-summary.txt").splitlines():
        fields = parse_kv(line)
        for direction in ("failover", "failback"):
            if f"{direction}_outage_s" in fields:
                record(values, anomalies, f"{direction}_outage_s",
                       fields[f"{direction}_outage_s"], "run-summary")
                record(values, anomalies, f"{direction}_lost_pings",
                       fields.get("lost_pings"), "run-summary")
    for source, key in (
        ("fw2_takeover_after_trigger_s", "fw2_takeover_s"),
        ("fw1_reclaim_after_trigger_s", "fw1_reclaim_s"),
        ("web_probe_failures", "web_probe_failures"),
        ("vip_tcp53_failures", "vip_tcp53_failures"),
    ):
        record(values, anomalies, key, summary.get(source), "run-summary")
    passed = to_bool(summary.get("passed"))
    if passed is not True:
        anomalies.append(f"run reported passed={passed}")
    if to_bool(summary.get("final_roles_valid")) is not True:
        anomalies.append("final roles invalid")

    transitions: dict[str, str] = {}
    for line in read_artifact(run_dir, "transitions.txt").splitlines():
        transitions.update(parse_kv(line))
        direction = line.split("_gap=")[0]
        if not line.startswith(("failover_gap=", "failback_gap=")):
            continue
        try:
            gap = json.loads(line.partition("=")[2])
        except json.JSONDecodeError:
            anomalies.append(f"transitions: invalid JSON in {direction}_gap")
            continue
        outage_key = f"{direction}_outage_s"
        cross_check(values, anomalies, outage_key,
                    to_float(str(gap.get("outage_s"))), "transitions")
        cross_check(values, anomalies, f"{direction}_lost_pings",
                    to_float(str(gap.get("lost_pings"))), "transitions")
    for value_key, source in (
        ("fw2_takeover_s", "fw2_master_after_trigger_s"),
        ("fw1_reclaim_s", "fw1_master_after_recover_trigger_s"),
    ):
        cross_check(values, anomalies, value_key,
                    to_float(transitions.get(source)), "transitions")

    probes: dict[str, str] = {}
    for line in read_artifact(run_dir, "probes.txt").splitlines():
        probes.update(parse_kv(line))
    for label, failures_key, value_key in (
        ("web", "web_failures", "web_probe_failures"),
        ("vip_tcp53", "vip_tcp53_failures", "vip_tcp53_failures"),
    ):
        failures = to_float(probes.get(failures_key))
        if failures:
            anomalies.append(f"probes: {failures:g} {label} failure(s)")
        if failures is not None and values.get(value_key) != failures:
            anomalies.append(f"{value_key} mismatch vs probes")
    return RunRecord(run_dir.name, passed is True, values, anomalies)


def record_metrics(experiment_id: str, fields: dict[str, str],
                   values: dict[str, float], anomalies: list[str]) -> None:
    for key, _label, _unit in METRICS.get(experiment_id, ()):
        if key in fields:
            record(values, anomalies, key, fields[key], "run-summary")


def record_flags(experiment_id: str, fields: dict[str, str],
                 values: dict[str, float], anomalies: list[str]) -> None:
    for key, _label, bad in FLAGS.get(experiment_id, ()):
        raw = fields.get(key)
        if raw is None:
            if key == "passed":
                anomalies.append("run-summary: missing passed")
            continue
        flag = to_bool(raw)
        if flag is None:
            anomalies.append(f"run-summary: invalid {key}={raw}")
            continue
        values[key] = float(flag)
        if bad is not None and flag is bad:
            anomalies.append(f"run-summary: {key}={flag}")


def parse_e03(run_dir: Path) -> RunRecord:
    """Outages and CARP timing after an unplanned FW1 power loss."""
    fields = summary_fields(run_dir)
    values: dict[str, float] = {}
    anomalies: list[str] = []
    record_metrics("E03", fields, values, anomalies)
    record_flags("E03", fields, values, anomalies)
    gaps = json_lines(read_artifact(run_dir, "timeline.txt"))
    for direction in ("lan_failover", "lan_failback", "wan_failover", "wan_failback"):
        cross_check(values, anomalies, f"{direction}_outage_s",
                    to_float(str(gaps.get(f"{direction}_gap", {}).get("outage_s"))),
                    "timeline")
    return RunRecord(run_dir.name, to_bool(fields.get("passed")),
                     values, anomalies)


def parse_e04(run_dir: Path) -> RunRecord:
    """pfsync ablation: session survival and FW2 states after FW1 power-off."""
    fields = summary_fields(run_dir)
    # The runner reports the cell outcome instead of a generic ``passed`` flag.
    if "passed" not in fields and "outcome_matches" in fields:
        fields["passed"] = fields["outcome_matches"]
    values: dict[str, float] = {}
    anomalies: list[str] = []
    for key, _label, _unit in METRICS["E04"]:
        raw = fields.get(key)
        if raw is None or raw == "None":
            continue  # a broken session legitimately has no value to report
        record(values, anomalies, key, raw, "run-summary")
    record_flags("E04", fields, values, anomalies)
    ssh = artifact_fields(run_dir, "ssh-session.txt")
    for key, source in (("ssh_ticks", "ticks_received"),
                        ("ssh_max_gap_s", "max_gap_s")):
        cross_check(values, anomalies, key, to_float(ssh.get(source)),
                    "ssh-session")
    iperf = artifact_fields(run_dir, "iperf3.txt")
    for key, source in (("iperf_bytes", "bytes_received"),
                        ("iperf_retransmits", "retransmits")):
        cross_check(values, anomalies, key, to_float(iperf.get(source)),
                    "iperf3")
    states = json_lines(read_artifact(run_dir, "state-table.txt"))
    for key, section in (("fw2_matching_states_before", "before_fault"),
                         ("fw2_matching_states_failover", "after_failover")):
        matching = (states.get(section) or {}).get("fw2", {}).get("matching")
        if isinstance(matching, (int, float)) and not isinstance(matching, bool):
            cross_check(values, anomalies, key, float(matching), "state-table")
    group = fields.get("cell")
    kept = {key: fields[key] for key in TEXT_FIELDS["E04"] if key in fields}
    return RunRecord(run_dir.name, to_bool(fields.get("passed")),
                     values, anomalies, group, kept)


def parse_kv_experiment(experiment_id: str, run_dir: Path) -> RunRecord:
    """Common parser: metrics/flags from run-summary plus group and text fields."""
    fields = summary_fields(run_dir)
    for source, target in RENAMES.get(experiment_id, ()):
        if source in fields and target not in fields:
            fields[target] = fields[source]
    values: dict[str, float] = {}
    anomalies: list[str] = []
    record_metrics(experiment_id, fields, values, anomalies)
    record_flags(experiment_id, fields, values, anomalies)
    group = fields.get(GROUP_FIELD.get(experiment_id, "")) \
        or GROUP_DEFAULT.get(experiment_id)
    kept = {key: fields[key] for key in TEXT_FIELDS.get(experiment_id, ())
            if key in fields}
    return RunRecord(run_dir.name, to_bool(fields.get("passed")),
                     values, anomalies, group, kept)


def parse_e08(run_dir: Path) -> RunRecord:
    """CARP timing per profile; the first run of a profile carries idle capture."""
    run = parse_kv_experiment("E08", run_dir)
    idle = artifact_fields(run_dir, "idle-capture.txt")
    for key in ("carp_packets", "rate_per_s", "role_flap_count"):
        if key in idle:
            record(run.values, run.anomalies, key, idle[key], "idle-capture")
    for key in ("per_vhid", "role_changes"):
        if key in idle:
            run.fields[key] = idle[key]
    return run


EXPERIMENT_PARSERS = {
    "E01": parse_e01, "E02": parse_e02, "E03": parse_e03,
    "E04": parse_e04,
    "E05": partial(parse_kv_experiment, "E05"),
    "E06": partial(parse_kv_experiment, "E06"),
    "E07": partial(parse_kv_experiment, "E07"),
    "E08": parse_e08,
}


def discover(
    raw_dir: Path,
    wanted: set[str] | None = None,
) -> tuple[list[tuple[Path, str, str]], list[tuple[str, str]]]:
    """Find complete, supported runs; never open artifacts of partial runs."""
    found: list[tuple[Path, str, str]] = []
    skipped: list[tuple[str, str]] = []
    for metadata_path in sorted(raw_dir.glob("*/metadata.json")):
        run_dir = metadata_path.parent
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            skipped.append((run_dir.name, f"unreadable metadata.json: {exc}"))
            continue
        if not isinstance(metadata, dict):
            skipped.append((run_dir.name, "metadata.json is not an object"))
            continue
        experiment_id = str(metadata.get("experiment_id", "")).upper()
        run_id = str(metadata.get("run_id") or run_dir.name)
        if wanted and experiment_id not in wanted:
            continue
        if experiment_id not in EXPERIMENT_PARSERS:
            skipped.append(
                (run_id, f"no parser for experiment {experiment_id} (yet)"))
            continue
        missing = [name for name in REQUIRED_ARTIFACTS.get(experiment_id, ())
                   if not (run_dir / name).is_file()]
        if missing:
            skipped.append((run_id, f"partial run: missing {', '.join(missing)}"))
            continue
        found.append((run_dir, run_id, experiment_id))
    return found, skipped


def analyse(
    raw_dir: Path,
    wanted: set[str] | None = None,
) -> tuple[dict[str, Report], list[tuple[str, str]]]:
    found, skipped = discover(raw_dir, wanted)
    reports: dict[str, Report] = {}
    for run_dir, run_id, experiment_id in found:
        report = reports.setdefault(experiment_id, Report(experiment_id))
        try:
            run = EXPERIMENT_PARSERS[experiment_id](run_dir)
        except Exception as exc:  # one malformed run must not abort the batch
            skipped.append((run_id, f"parser error: {exc}"))
            continue
        run.run_id = run_id
        report.runs.append(run)
    for report in reports.values():
        report.runs.sort(key=lambda run: run.run_id)
    return reports, skipped


def describe(values: list[float]) -> dict[str, float | int] | None:
    if not values:
        return None
    ordered = sorted(values)
    quartiles = (statistics.quantiles(ordered, n=4, method="inclusive")
                 if len(ordered) > 1 else [ordered[0]] * 3)
    q1, q3 = quartiles[0], quartiles[2]
    return {"n": len(ordered),
            "median": round(statistics.median(ordered), 4),
            "iqr": round(q3 - q1, 4),
            "min": round(ordered[0], 4),
            "max": round(ordered[-1], 4)}


def metrics_for(runs: list[RunRecord], experiment_id: str) -> dict:
    return {key: stats
            for key, _label, _unit in METRICS.get(experiment_id, ())
            if (stats := describe([run.values[key] for run in runs
                                   if key in run.values])) is not None}


def flag_counts(runs: list[RunRecord], experiment_id: str) -> dict:
    return {key: {"true": int(sum(run.values[key] for run in runs
                                 if key in run.values)),
                  "n": sum(key in run.values for run in runs)}
            for key, _label, _bad in FLAGS.get(experiment_id, ())
            if any(key in run.values for run in runs)}


def build_summary(reports: dict[str, Report], skipped: list[tuple[str, str]],
                  raw_dir: Path) -> dict:
    experiments = {}
    for experiment_id, report in sorted(reports.items()):
        runs = []
        for run in report.runs:
            entry = {"run_id": run.run_id, "passed": run.passed,
                     "values": dict(sorted(run.values.items())),
                     "anomalies": run.anomalies}
            if run.group:
                entry["group"] = run.group
            if run.fields:
                entry["fields"] = dict(sorted(run.fields.items()))
            runs.append(entry)
        experiment = {"n_runs": len(report.runs),
                      "metrics": metrics_for(report.runs, experiment_id),
                      "runs": runs,
                      "anomalies": report.anomalies()}
        if experiment_id in GROUP_FIELD:
            experiment["groups"] = {
                group: {"n_runs": len(group_runs),
                        "metrics": metrics_for(group_runs, experiment_id),
                        "flags": flag_counts(group_runs, experiment_id)}
                for group, group_runs in report.groups().items()}
        experiments[experiment_id] = experiment
    return {"source": str(raw_dir), "experiments": experiments,
            "skipped": [{"run_id": run_id, "reason": reason}
                        for run_id, reason in skipped]}


def metric_table(runs: list[RunRecord], specs) -> list[str]:
    lines = ["| Metric | n | Median | IQR | Min | Max |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for key, label, unit in specs:
        stats = describe([run.values[key] for run in runs if key in run.values])
        heading = f"{label} ({unit})" if unit else label
        if stats is None:
            lines.append(f"| {heading} | 0 | – | – | – | – |")
        else:
            lines.append(
                f"| {heading} | {stats['n']} | {stats['median']:.3f} "
                f"| {stats['iqr']:.3f} | {stats['min']:.3f} "
                f"| {stats['max']:.3f} |")
    return lines


def extras(runs: list[RunRecord], experiment_id: str) -> list[str]:
    lines = []
    parts = [f"{label} "
             f"{int(sum(run.values[key] for run in runs if key in run.values))}/"
             f"{sum(key in run.values for run in runs)}"
             for key, label, _bad in FLAGS.get(experiment_id, ())
             if any(key in run.values for run in runs)]
    if parts:
        lines.append("Flags: " + " · ".join(parts))
    parts = []
    for key in TEXT_FIELDS.get(experiment_id, ()):
        counts = Counter(run.fields[key] for run in runs if key in run.fields)
        if counts:
            shown = ", ".join(f"`{value[:60]}` ({count})"
                              for value, count in counts.most_common(3))
            parts.append(f"{key}: {shown}")
    if parts:
        lines.append("Values: " + " · ".join(parts))
    return lines


def render_markdown(reports: dict[str, Report], skipped: list[tuple[str, str]],
                    raw_dir: Path) -> str:
    lines = ["# Experiment evidence summary", "", f"Source: `{raw_dir}`", "",
             "Statistics: median and IQR (Q3 − Q1, linear-interpolation "
             "percentiles).", ""]
    if not reports:
        lines += ["No supported experiment runs found.", ""]
    for experiment_id, report in sorted(reports.items()):
        specs = METRICS.get(experiment_id, ())
        lines += [f"## {experiment_id}", "",
                  f"Runs analysed: {len(report.runs)}", ""]
        sections = ([(group, runs) for group, runs in report.groups().items()]
                    if experiment_id in GROUP_FIELD
                    else [(None, report.runs)])
        for group, runs in sections:
            if group is not None:
                lines += [f"### {group}", ""]
            lines += metric_table(runs, specs)
            for extra in extras(runs, experiment_id):
                lines += ["", extra]
            passed = sum(run.passed is True for run in runs)
            lines += ["", f"Passed runs: {passed}/{len(runs)}", ""]
        anomalies = report.anomalies()
        lines += ["Anomalies:" if anomalies else "Anomalies: none."]
        lines += [f"- {anomaly}" for anomaly in anomalies] + [""]
    if skipped:
        lines += ["## Skipped runs", ""]
        lines += [f"- `{run_id}`: {reason}" for run_id, reason in skipped] + [""]
    return "\n".join(lines)


def _pyplot():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt


def _run_points(runs: list[RunRecord], key: str) -> list[tuple[float, bool]]:
    return [(run.values[key], run.passed is True)
            for run in runs if key in run.values]


def _points(report: Report, key: str) -> list[tuple[float, bool]]:
    return _run_points(report.runs, key)


def _group_points(report: Report, group: str, key: str) -> list[tuple[float, bool]]:
    return _run_points(report.groups().get(group, []), key)


def _dot_plot(ax, groups: list[tuple[str, list[tuple[float, bool]]]],
              ylabel: str, title: str) -> None:
    for position, (_label, points) in enumerate(groups, start=1):
        offsets = [(i - (len(points) - 1) / 2) * 0.05 for i in range(len(points))]
        for offset, (value, ok) in zip(offsets, points):
            ax.scatter(position + offset, value, s=30, zorder=3,
                       color="#2e7d32" if ok else "#c62828")
        if points:
            median = statistics.median(value for value, _ in points)
            ax.hlines(median, position - 0.24, position + 0.24,
                      colors="#1f3a5f", linewidth=2, zorder=4)
            ax.annotate(f"median {median:.3f}", (position + 0.06, median),
                        textcoords="offset points", xytext=(6, 5), fontsize=8)
    ax.set_xticks(range(1, len(groups) + 1))
    ax.set_xticklabels([label for label, _ in groups])
    ax.set_ylabel(ylabel)
    ax.set_title(title)
    ax.grid(axis="y", linestyle=":", alpha=0.6)
    ax.margins(y=0.18)


def plot_e01(report: Report, path: Path) -> None:
    plt = _pyplot()
    figure, ax = plt.subplots(figsize=(6.4, 4.2))
    _dot_plot(ax, [("create", _points(report, "create_latency_s")),
                   ("remove", _points(report, "remove_latency_s"))],
              "Sync latency (s)", "Alias sync FW1 to FW2")
    figure.savefig(path, dpi=100)
    plt.close(figure)


def plot_e02(report: Report, path: Path) -> None:
    plt = _pyplot()
    figure, (left, right) = plt.subplots(1, 2, figsize=(10.0, 4.4))
    _dot_plot(left, [("failover", _points(report, "failover_outage_s")),
                     ("failback", _points(report, "failback_outage_s"))],
              "Ping outage (s)", "Outage during transition")
    left.set_ylim(bottom=0)
    _dot_plot(right, [("FW2 takeover", _points(report, "fw2_takeover_s")),
                      ("FW1 reclaim", _points(report, "fw1_reclaim_s"))],
              "Duration after trigger (s)", "CARP transition time")
    figure.savefig(path, dpi=100)
    plt.close(figure)


def _dot_figure(path: Path, panels: list[tuple[list, str, str, bool]],
                figsize: tuple[float, float]) -> None:
    """One row of dot-plot panels: (groups, ylabel, title, start y at zero)."""
    plt = _pyplot()
    figure, grid = plt.subplots(1, len(panels), figsize=figsize, squeeze=False)
    for ax, (groups, ylabel, title, zero) in zip(grid[0], panels):
        _dot_plot(ax, groups, ylabel, title)
        if zero:
            ax.set_ylim(bottom=0)
        ax.tick_params(axis="x", labelsize=8)
    figure.tight_layout()
    figure.savefig(path, dpi=100)
    plt.close(figure)


def plot_e03(report: Report, path: Path) -> None:
    _dot_figure(path, [
        ([("LAN failover", _points(report, "lan_failover_outage_s")),
          ("LAN failback", _points(report, "lan_failback_outage_s")),
          ("WAN failover", _points(report, "wan_failover_outage_s")),
          ("WAN failback", _points(report, "wan_failback_outage_s"))],
         "Ping outage (s)", "Power-loss outage (E03)", True),
        ([("FW2 takeover", _points(report, "fw2_takeover_after_trigger_s")),
          ("FW1 boot", _points(report, "fw1_boot_to_master_s"))],
         "Duration (s)", "CARP timing (E03)", False),
    ], (10.4, 4.6))


def _bar_plot(ax, groups: list[str], series: list[tuple[str, list[float]]],
              ylabel: str, title: str) -> None:
    width = 0.8 / max(1, len(series))
    for index, (label, heights) in enumerate(series):
        positions = [pos + (index - (len(series) - 1) / 2) * width
                     for pos in range(1, len(groups) + 1)]
        bars = ax.bar(positions, heights, width=width, label=label)
        ax.bar_label(bars, fmt="%.2f", fontsize=7, padding=2)
    ax.set_xticks(range(1, len(groups) + 1))
    ax.set_xticklabels(groups, fontsize=8)
    ax.set_ylabel(ylabel)
    ax.set_title(title)
    ax.legend(fontsize=8)
    ax.grid(axis="y", linestyle=":", alpha=0.6)
    ax.margins(y=0.18)


def _rate(runs: list[RunRecord], key: str) -> float:
    values = [run.values[key] for run in runs if key in run.values]
    return sum(values) / len(values) if values else 0.0


def plot_e04(report: Report, path: Path) -> None:
    plt = _pyplot()
    grouped = report.groups()
    # ON is the control cell, OFF the ablation: keep that reading order.
    groups = sorted(grouped, key=lambda group: (group != "pfsync-on", group))
    labels = [f"{group}\n(n={len(grouped[group])})" for group in groups]
    figure, (left, right) = plt.subplots(1, 2, figsize=(10.2, 4.6))
    _bar_plot(left, labels,
              [("SSH survived", [_rate(grouped[g], "ssh_survived")
                                 for g in groups]),
               ("iperf survived", [_rate(grouped[g], "iperf_survived")
                                   for g in groups]),
               ("outcome as expected", [_rate(grouped[g], "outcome_matches")
                                        for g in groups])],
              "Rate over runs (1 = all)", "Session survival after FW1 power-off")
    left.set_ylim(0, 1.3)
    states = [(f"{group}\nbefore",
               _group_points(report, group, "fw2_matching_states_before"))
              for group in groups]
    states += [(f"{group}\nafter",
                _group_points(report, group, "fw2_matching_states_failover"))
               for group in groups]
    _dot_plot(right, states, "Matching states on FW2",
              "pfsync state preservation")
    right.tick_params(axis="x", labelsize=8)
    figure.tight_layout()
    figure.savefig(path, dpi=100)
    plt.close(figure)


def plot_e05(report: Report, path: Path) -> None:
    groups = sorted(report.groups())
    panels = []
    for phase, title in (("down", "During link loss"),
                         ("recover", "After link restore")):
        specs = [(f"{group} {link.upper()}",
                  _group_points(report, group, f"{link}_{phase}_outage_s"))
                 for group in groups for link in ("lan", "wan")]
        panels.append((specs, "Ping outage (s)", title, True))
    _dot_figure(path, panels, (11.0, 4.8))


def plot_e06(report: Report, path: Path) -> None:
    groups = sorted(report.groups())
    _dot_figure(path, [
        ([(group, _group_points(report, group, "time_to_lease_s"))
          for group in groups], "Time to lease (s)", "DHCP lease time", True),
        ([(group, _group_points(report, group, "probe_attempts"))
          for group in groups], "Probe attempts", "DHCP probe attempts", False),
    ], (9.6, 4.4))


def plot_e07(report: Report, path: Path) -> None:
    _dot_figure(path, [
        ([("main", _group_points(report, "main", "outage_failover_s"))],
         "VIP outage (s)", "WAN VIP failover", True),
        ([("physical off OK", _group_points(report, "negative-control",
                                            "physical_url_off_success")),
          ("physical off FAIL", _group_points(report, "negative-control",
                                              "physical_url_off_failures"))],
         "Samples", "Negative control (physical URL)", False),
    ], (9.6, 4.4))


def plot_e08(report: Report, path: Path) -> None:
    groups = sorted(report.groups())
    outages = [(f"{group} {kind}",
                _group_points(report, group, f"{kind}_outage_s"))
               for group in groups for kind in ("failover", "failback")]
    _dot_figure(path, [
        (outages, "Ping outage (s)", "Outage by CARP profile", True),
        ([(group, _group_points(report, group, "rate_per_s"))
          for group in groups], "CARP packets/s", "Idle heartbeat rate", False),
    ], (10.6, 4.8))


FIGURES = {"E01": ("e01_sync_latency.png", plot_e01),
           "E02": ("e02_failover_outage.png", plot_e02),
           "E03": ("e03_failover_outage.png", plot_e03),
           "E04": ("e04_pfsync_ablation.png", plot_e04),
           "E05": ("e05_link_loss.png", plot_e05),
           "E06": ("e06_dhcp_failover.png", plot_e06),
           "E07": ("e07_wan_vip_forward.png", plot_e07),
           "E08": ("e08_carp_timing.png", plot_e08)}


def write_outputs(reports: dict[str, Report], skipped: list[tuple[str, str]],
                  raw_dir: Path, out_dir: Path) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(
        json.dumps(build_summary(reports, skipped, raw_dir), indent=2) + "\n",
        encoding="utf-8")
    (out_dir / "summary.md").write_text(
        render_markdown(reports, skipped, raw_dir), encoding="utf-8")
    warnings: list[str] = []
    for experiment_id, report in sorted(reports.items()):
        if experiment_id not in FIGURES or not report.runs:
            continue
        name, plotter = FIGURES[experiment_id]
        try:
            plotter(report, out_dir / name)
        except Exception as exc:  # figures are optional; never abort the batch
            warnings.append(f"{experiment_id}: figure skipped ({exc})")
    return warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR,
                        help=f"evidence root (default: {DEFAULT_RAW_DIR})")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR,
                        help=f"output directory (default: {DEFAULT_OUT_DIR})")
    parser.add_argument("--experiment", action="append", metavar="ID",
                        help="only analyse this experiment_id (repeatable)")
    args = parser.parse_args(argv)
    raw_dir, out_dir = args.raw_dir.expanduser().resolve(), \
        args.out_dir.expanduser().resolve()
    if not raw_dir.is_dir():
        print(f"error: raw evidence directory not found: {raw_dir}",
              file=sys.stderr)
        return 2
    try:
        out_dir.relative_to(raw_dir)
        print(f"error: refusing to write inside raw evidence: {out_dir}",
              file=sys.stderr)
        return 2
    except ValueError:
        pass
    wanted = {item.upper() for item in args.experiment} if args.experiment else None
    reports, skipped = analyse(raw_dir, wanted)
    warnings = write_outputs(reports, skipped, raw_dir, out_dir)
    count = sum(len(report.runs) for report in reports.values())
    print(f"analysed {count} run(s) in {len(reports)} experiment(s) -> {out_dir}")
    for run_id, reason in skipped:
        print(f"skipped {run_id}: {reason}", file=sys.stderr)
    for warning in warnings:
        print(f"warning: {warning}", file=sys.stderr)
    if wanted and not reports:
        print(f"error: no supported runs found for {', '.join(sorted(wanted))}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
