"""Unit tests for tools/analyze_results.py (synthetic evidence only)."""
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "analyze_results", TOOLS_DIR / "analyze_results.py")
analyze = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(analyze)


class TestAnalyzeResults(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.raw = Path(self._tmp.name) / "raw"
        self.out = Path(self._tmp.name) / "out"
        self.raw.mkdir()

    def _main(self, *args):
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            return analyze.main(list(args))

    def _write(self, run_id, experiment, files):
        run = self.raw / run_id
        run.mkdir()
        metadata = {"run_id": run_id, "experiment_id": experiment}
        (run / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
        for name, text in files.items():
            (run / name).write_text(text, encoding="utf-8")

    def _summary(self, run_id, experiment, text, files=None):
        self._write(run_id, experiment,
                    {"run-summary.txt": text, **(files or {})})

    def _analyse(self):
        self.assertEqual(
            self._main("--raw-dir", str(self.raw), "--out-dir", str(self.out)), 0)
        return json.loads((self.out / "summary.json").read_text())

    def _e04_run(self, run_id, cell, *, ssh, iperf, ticks, max_gap,
                 states_before, states_failover, outcome, expected,
                 iperf_bytes, iperf_retransmits, gap):
        snapshot = {"pfsync-on": "services-ready",
                    "pfsync-off": "services-ready-pfsync-off"}[cell]
        self._summary(run_id, "E04", (
            f"run_id={run_id} cell={cell} snapshot={snapshot}\n"
            "fw2_master_after_trigger_s=3.300\n"
            f"ssh_exit=0 ssh_timed_out=False ssh_ticks={ticks} "
            f"ssh_max_gap_s={max_gap} ssh_survived={ssh}\n"
            f"iperf_exit=0 iperf_timed_out=False iperf_bytes={iperf_bytes} "
            f"iperf_retransmits={iperf_retransmits} iperf_survived={iperf}\n"
            f"fw2_matching_states_before={states_before} "
            f"fw2_matching_states_failover={states_failover} "
            "fw1_matching_states_before=10\n"
            f"lan_outage_s={gap} lost_pings=16\n"
            f"outcome={outcome} expected={expected} "
            f"outcome_matches={outcome == expected}\n"),
            files={
                "ssh-session.txt": f"ticks_received={ticks} "
                                   f"max_gap_s={max_gap} survived={ssh}\n",
                "iperf3.txt": f"bytes_received={iperf_bytes} "
                              f"retransmits={iperf_retransmits} "
                              f"survived={iperf}\n",
                "state-table.txt": (
                    "before_fault="
                    + json.dumps({"fw2": {"matching": int(states_before)}})
                    + "\nafter_failover="
                    + json.dumps({"fw2": {"matching": int(states_failover)}})
                    + "\n"),
                "ping-lan.txt": "successes=275\n",
            })

    def test_metrics_skips_markdown_and_readonly_guard(self):
        self._write("20260101T000001Z-e01-r01", "E01", {
            "alias-sync.txt": "create_result ok=true latency_s=1.5\n"
                              "remove_result ok=true latency_s=2.5\n",
            "run-summary.txt": "create_ok=True remove_ok=True\n"})
        self._write("20260101T000002Z-e99-r01", "E99", {})
        self._write("20260101T000003Z-e01-r02", "E01", {})
        args = ["--raw-dir", str(self.raw), "--out-dir", str(self.out)]
        self.assertEqual(self._main(*args), 0)
        summary = json.loads((self.out / "summary.json").read_text())
        create = summary["experiments"]["E01"]["metrics"]["create_latency_s"]
        self.assertEqual((create["n"], create["median"]), (1, 1.5))
        reasons = " ".join(item["reason"] for item in summary["skipped"])
        self.assertIn("no parser for experiment E99", reasons)
        self.assertIn("partial run", reasons)
        self.assertIn("## E01", (self.out / "summary.md").read_text())
        refusal = self._main("--raw-dir", str(self.raw),
                             "--out-dir", str(self.raw / "out"))
        self.assertEqual(refusal, 2)
        self.assertFalse((self.raw / "out").exists())

    def test_e03_power_loss_metrics_and_timeline(self):
        self._summary("20260101T000001Z-e03-r01", "E03", (
            "lan_failover_outage_s=2.920 lost=14\n"
            "lan_failback_outage_s=0.000 lost=0\n"
            "wan_failover_outage_s=2.921 lost=14\n"
            "wan_failback_outage_s=0.000 lost=0\n"
            "fw2_takeover_after_trigger_s=3.056\nfw1_boot_to_master_s=40.842\n"
            "final_roles_valid=True double_master_final=False passed=True\n"),
            files={"timeline.txt": 'lan_failover_gap={"outage_s": 2.920}\n'})
        experiment = self._analyse()["experiments"]["E03"]
        self.assertEqual(
            experiment["metrics"]["lan_failover_outage_s"]["median"], 2.92)
        self.assertTrue(experiment["runs"][0]["passed"])
        self.assertEqual(experiment["anomalies"], [])

    def test_e04_pfsync_ablation_groups_flags_and_figure(self):
        self._e04_run("20260101T000001Z-e04-r01", "pfsync-on",
                      ssh="True", iperf="True", ticks="60", max_gap="4.354",
                      states_before="10", states_failover="10",
                      outcome="survived", expected="survived",
                      iperf_bytes="150077440", iperf_retransmits="141",
                      gap="3.336")
        self._e04_run("20260101T000002Z-e04-r06", "pfsync-off",
                      ssh="False", iperf="False", ticks="12", max_gap="31.000",
                      states_before="10", states_failover="0",
                      outcome="broken", expected="broken",
                      iperf_bytes="0", iperf_retransmits="None",
                      gap="3.500")
        self._e04_run("20260101T000003Z-e04-r07", "pfsync-off",
                      ssh="True", iperf="False", ticks="30", max_gap="20.000",
                      states_before="10", states_failover="4",
                      outcome="ambiguous", expected="broken",
                      iperf_bytes="1048576", iperf_retransmits="12",
                      gap="3.400")
        experiment = self._analyse()["experiments"]["E04"]
        self.assertEqual(sorted(experiment["groups"]),
                         ["pfsync-off", "pfsync-on"])
        on = experiment["groups"]["pfsync-on"]
        self.assertEqual(on["n_runs"], 1)
        self.assertEqual(
            on["metrics"]["fw2_matching_states_failover"]["median"], 10)
        self.assertEqual(on["flags"]["ssh_survived"], {"true": 1, "n": 1})
        off = experiment["groups"]["pfsync-off"]
        self.assertEqual(off["flags"]["ssh_survived"], {"true": 1, "n": 2})
        self.assertEqual(off["flags"]["iperf_survived"], {"true": 0, "n": 2})
        self.assertEqual(off["flags"]["outcome_matches"], {"true": 1, "n": 2})
        runs = experiment["runs"]
        self.assertEqual([run["passed"] for run in runs],
                         [True, True, False])
        self.assertNotIn("iperf_retransmits", runs[1]["values"])
        self.assertIn("outcome_matches=False", " ".join(runs[2]["anomalies"]))
        self.assertEqual(runs[2]["fields"]["outcome"], "ambiguous")
        markdown = (self.out / "summary.md").read_text()
        self.assertIn("## E04", markdown)
        self.assertIn("### pfsync-off", markdown)
        if importlib.util.find_spec("matplotlib") is not None:
            figure = self.out / "e04_pfsync_ablation.png"
            self.assertTrue(figure.is_file())
            self.assertGreater(figure.stat().st_size, 0)

    def test_e05_groups_runs_per_cell(self):
        for run_id, cell, lan in (
                ("20260101T000001Z-e05-r01", "lan-down", "2.700"),
                ("20260101T000002Z-e05-r02", "wan-down", "0.000")):
            self._summary(run_id, "E05", (
                f"cell={cell}\nfw2_master_both_during=True "
                "fw1_demotion_max=240\n"
                f"lan_down_outage_s={lan} wan_down_outage_s=0.000\n"
                "hypothesis_pattern=True passed=True\n"))
        experiment = self._analyse()["experiments"]["E05"]
        self.assertEqual(sorted(experiment["groups"]), ["lan-down", "wan-down"])
        self.assertEqual(experiment["groups"]["lan-down"]["metrics"]
                         ["lan_down_outage_s"]["median"], 2.7)
        self.assertEqual(experiment["runs"][0]["fields"]["cell"], "lan-down")

    def test_e06_normalises_offer_and_time_to_lease(self):
        self._summary("20260101T000001Z-e06-r01", "E06", (
            "cell=control-fw1-up\nprobe_success=True offered_ip=10.10.20.150 "
            "options_vip=True\ntime_to_lease_s=2.500 lease_present_fw2=True "
            "passed=True\n"))
        self._summary("20260101T000002Z-e06-r06", "E06", (
            "cell=fault-fw1-off\nprobe_attempts=4 probe_success=True "
            "offer=10.10.20.151\ntime_to_lease_from_poweroff_s=12.000 "
            "lease_converged_after_restart=True passed=True\n"))
        experiment = self._analyse()["experiments"]["E06"]
        fault = experiment["groups"]["fault-fw1-off"]
        self.assertEqual(fault["metrics"]["time_to_lease_s"]["median"], 12.0)
        self.assertEqual(fault["metrics"]["probe_attempts"]["median"], 4)
        self.assertEqual(experiment["runs"][1]["fields"]["offered_ip"],
                         "10.10.20.151")

    def test_e07_negative_control_is_its_own_group(self):
        self._summary("20260101T000001Z-e07-r01", "E07", (
            "url=http://10.10.10.254:8080/\nmarker_ok=True "
            "outage_failover_s=2.000\nfailures_during_fw1_off=2 "
            "successes_during_fw1_off=10\ntail_clean=True passed=True\n"))
        self._summary("20260101T000002Z-e07-r06", "E07", (
            "mode=negative-control\nphysical_url_baseline_ok=True "
            "physical_url_off_success=0 physical_url_off_failures=5\n"
            "negative_expected_break=True passed=True\n"))
        groups = self._analyse()["experiments"]["E07"]["groups"]
        self.assertEqual(sorted(groups), ["main", "negative-control"])
        self.assertEqual(groups["main"]["metrics"]
                         ["outage_failover_s"]["median"], 2.0)
        self.assertEqual(groups["negative-control"]["metrics"]
                         ["physical_url_off_failures"]["median"], 5)

    def test_e08_profile_groups_and_idle_capture(self):
        self._summary("20260101T000001Z-e08-r01", "E08", (
            "profile=A\nfailover_outage_s=2.500 failback_outage_s=0.000\n"
            "fw2_takeover_after_trigger_s=3.000 fw1_boot_to_master_s=40.000\n"
            "final_roles_valid=True passed=True\n"),
            files={"idle-capture.txt":
                   'carp_packets=120 rate_per_s=2.000 per_vhid={"1":60}\n'
                   "role_flap_count=0 role_changes=[]\n"})
        self._summary("20260101T000002Z-e08-r02", "E08", (
            "profile=B\nfailover_outage_s=4.500 failback_outage_s=0.000\n"
            "final_roles_valid=True passed=True\n"))
        groups = self._analyse()["experiments"]["E08"]["groups"]
        self.assertEqual(sorted(groups), ["A", "B"])
        self.assertEqual(groups["A"]["metrics"]["rate_per_s"]["median"], 2.0)
        self.assertNotIn("rate_per_s", groups["B"]["metrics"])


if __name__ == "__main__":
    unittest.main()
