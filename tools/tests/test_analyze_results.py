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

    def test_metrics_skips_markdown_and_readonly_guard(self):
        self._write("20260101T000001Z-e01-r01", "E01", {
            "alias-sync.txt": "create_result ok=true latency_s=1.5\n"
                              "remove_result ok=true latency_s=2.5\n",
            "run-summary.txt": "create_ok=True remove_ok=True\n"})
        self._write("20260101T000002Z-e03-r01", "E03", {})
        self._write("20260101T000003Z-e01-r02", "E01", {})
        args = ["--raw-dir", str(self.raw), "--out-dir", str(self.out)]
        self.assertEqual(self._main(*args), 0)
        summary = json.loads((self.out / "summary.json").read_text())
        create = summary["experiments"]["E01"]["metrics"]["create_latency_s"]
        self.assertEqual((create["n"], create["median"]), (1, 1.5))
        reasons = " ".join(item["reason"] for item in summary["skipped"])
        self.assertIn("no parser for experiment E03", reasons)
        self.assertIn("partial run", reasons)
        self.assertIn("## E01", (self.out / "summary.md").read_text())
        refusal = self._main("--raw-dir", str(self.raw),
                             "--out-dir", str(self.raw / "out"))
        self.assertEqual(refusal, 2)
        self.assertFalse((self.raw / "out").exists())


if __name__ == "__main__":
    unittest.main()
