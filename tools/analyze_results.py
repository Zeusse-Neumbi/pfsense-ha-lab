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
from dataclasses import dataclass, field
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
}
# A run missing one of these is partial: skip it without reading further.
REQUIRED_ARTIFACTS = {
    "E01": ("alias-sync.txt", "run-summary.txt"),
    "E02": ("run-summary.txt", "transitions.txt", "probes.txt"),
}


@dataclass
class RunRecord:
    run_id: str
    passed: bool | None
    values: dict[str, float] = field(default_factory=dict)
    anomalies: list[str] = field(default_factory=list)


@dataclass
class Report:
    experiment_id: str
    runs: list[RunRecord] = field(default_factory=list)

    def values(self, key: str) -> list[float]:
        return [r.values[key] for r in self.runs if key in r.values]

    def anomalies(self) -> list[str]:
        return [f"{r.run_id}: {a}" for r in self.runs for a in r.anomalies]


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
    summary: dict[str, str] = {}
    for line in read_artifact(run_dir, "run-summary.txt").splitlines():
        summary.update(parse_kv(line))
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
    summary: dict[str, str] = {}
    for line in read_artifact(run_dir, "run-summary.txt").splitlines():
        fields = parse_kv(line)
        summary.update(fields)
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


EXPERIMENT_PARSERS = {"E01": parse_e01, "E02": parse_e02}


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


def build_summary(reports: dict[str, Report], skipped: list[tuple[str, str]],
                  raw_dir: Path) -> dict:
    experiments = {}
    for experiment_id, report in sorted(reports.items()):
        metrics = {}
        for key, _label, _unit in METRICS.get(experiment_id, ()):
            stats = describe(report.values(key))
            if stats is not None:
                metrics[key] = stats
        experiments[experiment_id] = {
            "n_runs": len(report.runs),
            "metrics": metrics,
            "runs": [{"run_id": run.run_id, "passed": run.passed,
                      "values": dict(sorted(run.values.items())),
                      "anomalies": run.anomalies} for run in report.runs],
            "anomalies": report.anomalies(),
        }
    return {"source": str(raw_dir), "experiments": experiments,
            "skipped": [{"run_id": run_id, "reason": reason}
                        for run_id, reason in skipped]}


def render_markdown(reports: dict[str, Report], skipped: list[tuple[str, str]],
                    raw_dir: Path) -> str:
    lines = ["# Experiment evidence summary", "", f"Source: `{raw_dir}`", "",
             "Statistics: median and IQR (Q3 − Q1, linear-interpolation "
             "percentiles).", ""]
    if not reports:
        lines += ["No supported experiment runs found.", ""]
    for experiment_id, report in sorted(reports.items()):
        specs = METRICS.get(experiment_id, ())
        lines += [f"## {experiment_id}", "", f"Runs analysed: {len(report.runs)}", "",
                  "| Metric | n | Median | IQR | Min | Max |",
                  "| --- | ---: | ---: | ---: | ---: | ---: |"]
        for key, label, unit in specs:
            stats = describe(report.values(key))
            if stats is None:
                lines.append(f"| {label} ({unit}) | 0 | – | – | – | – |")
            else:
                lines.append(
                    f"| {label} ({unit}) | {stats['n']} | {stats['median']:.3f} "
                    f"| {stats['iqr']:.3f} | {stats['min']:.3f} "
                    f"| {stats['max']:.3f} |")
        passed = sum(run.passed is True for run in report.runs)
        lines += ["", f"Passed runs: {passed}/{len(report.runs)}", ""]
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


def _points(report: Report, key: str) -> list[tuple[float, bool]]:
    return [(run.values[key], run.passed is True)
            for run in report.runs if key in run.values]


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
    figure.savefig(path, dpi=150)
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
    figure.savefig(path, dpi=150)
    plt.close(figure)


FIGURES = {"E01": ("e01_sync_latency.png", plot_e01),
           "E02": ("e02_failover_outage.png", plot_e02)}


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
