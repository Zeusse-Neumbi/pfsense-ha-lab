"""Issue #47 tests: offsets, overflow, artifact presence/readability.

Unreadable artifacts use a directory-as-file and a mocked read probe, so
tests stay deterministic as root (chmod 000 would still be readable).
Run: python3 -m unittest discover -s tools/tests -v
"""
import contextlib
import importlib.util
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS_DIR = Path(__file__).resolve().parents[1]
ROOT = TOOLS_DIR.parent


def _load_tool(name: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


check_evidence = _load_tool("check_evidence")
RUN_ID = "20261212T120000Z-e03-r01"


def valid_metadata(**overrides):
    data = {
        "run_id": RUN_ID, "experiment_id": "E03", "hypothesis": "H1",
        "started_utc": "2026-12-12T12:00:00Z", "operator": "tester",
        "git_commit": "0123abc", "snapshot": "ha-working",
        "pfsense_version": "2.7.2",
        "config_sha256": {"fw1": "a" * 64, "fw2": "b" * 64}, "notes": "",
        "artifacts": [{"path": "ping.log",
                       "sha256": "9b75290f6a6359a2a3471022cbba4b724e45105b313ae8f6c103a2f79e82a857",
                       "bytes": 4}],  # sha256/bytes of the "log\n" fixture
    }
    data.update(overrides)
    return data


def write_run(root: Path, metadata: dict, present=(), dirs=()) -> Path:
    run_dir = root / "results" / "raw" / RUN_ID
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    for rel in present:
        target = run_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("log\n", encoding="utf-8")
    for rel in dirs:
        (run_dir / rel).mkdir(parents=True, exist_ok=True)
    return run_dir


class TestOffsetValidation(unittest.TestCase):
    def test_valid_offsets_accepted(self):
        for value in ("2026-12-12T12:00:00Z", "2026-12-12T12:00:00+02:00",
                      "2026-12-12T12:00:00-05:30", "2026-12-12T12:00:00+23:59",
                      "2026-12-12T12:00:00+00:00", "2026-12-12T12:00:00.5+02:00"):
            with self.subTest(value=value):
                errors = check_evidence.validate_metadata(valid_metadata(started_utc=value))
                self.assertEqual(errors, [])

    def test_bad_offset_minutes_and_hours_rejected(self):
        for value in ("2026-12-12T12:00:00+02:60", "2026-12-12T12:00:00+02:99",
                      "2026-12-12T12:00:00-05:60", "2026-12-12T12:00:00+24:00",
                      "2026-12-12T12:00:00+99:00", "2026-12-12T12:00:00+0260",
                      "2026-12-12T12:00:00"):  # last: offset is required
            with self.subTest(value=value):
                self.assertFalse(check_evidence._parse_datetime(value))
                errors = check_evidence.validate_metadata(valid_metadata(started_utc=value))
                self.assertTrue(any("started_utc" in e for e in errors), errors)

    def test_overflow_dates_fail_cleanly_not_raise(self):
        # Boundary dates whose UTC conversion overflows, plus a huge year.
        for value in ("9999-12-31T23:59:59-01:00", "9999-12-31T23:59:59-23:59",
                      "0001-01-01T00:00:00+01:00", "999999999-01-01T00:00:00Z"):
            with self.subTest(value=value):
                self.assertFalse(check_evidence._parse_datetime(value))
                errors = check_evidence.validate_metadata(valid_metadata(started_utc=value))
                self.assertTrue(any("started_utc" in e for e in errors), errors)

    def test_schema_pattern_agrees_on_offsets(self):
        schema = json.loads((ROOT / "results" / "metadata.schema.json").read_text(encoding="utf-8"))
        pattern = schema["properties"]["started_utc"]["pattern"]
        for value, ok in (("2026-12-12T12:00:00Z", True), ("2026-12-12T12:00:00+23:59", True),
                          ("2026-12-12T12:00:00-05:30", True), ("2026-12-12T12:00:00+02:60", False),
                          ("2026-12-12T12:00:00+24:00", False), ("2026-12-12T12:00:00+0260", False)):
            with self.subTest(value=value):
                self.assertEqual(bool(re.match(pattern, value)), ok)
                self.assertEqual(check_evidence._parse_datetime(value), ok)


class TestArtifactPresence(unittest.TestCase):
    def test_absent_captures_allowed_case_insensitive(self):
        metadata = valid_metadata(artifacts=[
            {"path": "capture.pcap", "sha256": "c" * 64},
            {"path": "capture.PCAPNG", "sha256": "d" * 64},
            {"path": "sub/x.PcAp", "sha256": "e" * 64}])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = write_run(root, metadata)  # no artifact files present
            self.assertEqual(check_evidence.check_root(root), ([], 1))
            errors = check_evidence.validate_metadata_file(run_dir / "metadata.json", run_dir_name=RUN_ID)
            self.assertEqual(errors, [])

    def test_absent_non_capture_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = write_run(root, valid_metadata())  # ping.log absent
            errors, count = check_evidence.check_root(root)
            self.assertEqual(count, 1)
            self.assertTrue(any("artifacts[0]" in e and "missing" in e for e in errors), errors)
            self.assertTrue(any(".pcap" in e for e in errors), errors)
            errors = check_evidence.validate_metadata_file(run_dir / "metadata.json", run_dir_name=RUN_ID)
            self.assertTrue(any("artifacts[0]" in e for e in errors), errors)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(check_evidence.main([str(root)]), 1)

    def test_present_artifacts_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log_sha = "9b75290f6a6359a2a3471022cbba4b724e45105b313ae8f6c103a2f79e82a857"
            metadata = valid_metadata(artifacts=[
                {"path": "ping.log", "sha256": log_sha, "bytes": 4},
                {"path": "capture.pcap", "sha256": log_sha}])
            write_run(root, metadata, present=("ping.log", "capture.pcap"))
            self.assertEqual(check_evidence.check_root(root), ([], 1))

    def test_unreadable_artifact_directory_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_run(root, valid_metadata(), dirs=("ping.log",))
            errors, _count = check_evidence.check_root(root)
            self.assertTrue(any("artifacts[0]" in e and "cannot be read" in e for e in errors), errors)

    def test_unreadable_artifact_oserror_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = write_run(root, valid_metadata(), present=("ping.log",))
            with mock.patch.object(check_evidence, "_sha256_and_size_of_file",
                                   side_effect=OSError("Permission denied (simulated)")):
                errors = check_evidence.validate_metadata_file(run_dir / "metadata.json", run_dir_name=RUN_ID)
            self.assertTrue(any("artifacts[0]" in e and "cannot be read" in e and "simulated" in e
                                for e in errors), errors)

    def test_nul_byte_artifact_path_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            metadata = valid_metadata(artifacts=[{"path": "bad\x00.log", "sha256": "c" * 64}])
            errors = check_evidence.validate_metadata(metadata, run_dir=Path(tmp))
            self.assertTrue(any("artifacts[0]" in e and "cannot be read" in e for e in errors), errors)

    def test_pure_validate_without_run_dir_skips_filesystem(self):
        self.assertEqual(check_evidence.validate_metadata(valid_metadata()), [])


if __name__ == "__main__":
    unittest.main()
