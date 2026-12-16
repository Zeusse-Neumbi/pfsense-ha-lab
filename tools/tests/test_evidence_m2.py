"""M2 infrastructure gate evidence tests (#13, offline).

M2 is infrastructure gate evidence (host NAT / cloud connectivity), not an
experiment repetition, but it uses the same run/metadata/append-only contract
as experiments E01..E08.

Run: python3 -m unittest discover -s tools/tests -v
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parents[1]
REPO = TOOLS_DIR.parent
M2_RUN_ID = "20261215T090000Z-m2-r01"
LOG = b"log\n"
LOG_SHA = hashlib.sha256(LOG).hexdigest()


def _load_tool(name: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


check_evidence = _load_tool("check_evidence")
check_evidence_policy = _load_tool("check_evidence_policy")


def m2_metadata(**overrides) -> dict:
    data = {
        "run_id": M2_RUN_ID,
        "experiment_id": "M2",
        "hypothesis": "H0-baseline",
        "started_utc": "2026-12-15T09:00:00Z",
        "operator": "tester",
        "git_commit": "0123abc",
        "snapshot": "ha-working",
        "pfsense_version": "2.7.2",
        "config_sha256": {"fw1": "a" * 64, "fw2": "b" * 64},
        "notes": "infrastructure gate: host NAT / cloud connectivity",
        "artifacts": [{"path": "ping.log", "sha256": LOG_SHA, "bytes": len(LOG)}],
    }
    data.update(overrides)
    return data


def write_run(root: Path, run_id: str, metadata: dict,
              files: dict | None = None) -> Path:
    run_dir = root / "results" / "raw" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
    )
    for rel, content in (files or {}).items():
        target = run_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return run_dir


class TestValidatorM2(unittest.TestCase):
    def test_valid_m2_metadata_and_run_dir_pass(self):
        self.assertEqual(check_evidence.validate_metadata(m2_metadata()), [])
        self.assertEqual(
            check_evidence.validate_metadata(m2_metadata(), run_dir_name=M2_RUN_ID),
            [],
        )
        self.assertEqual(check_evidence.experiment_from_run_id(M2_RUN_ID), "M2")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_run(root, M2_RUN_ID, m2_metadata(), {"ping.log": LOG})
            self.assertEqual(check_evidence.check_root(root), ([], 1))

    def test_m2_experiment_must_match_run_id(self):
        errors = check_evidence.validate_metadata(
            m2_metadata(experiment_id="E03"), run_dir_name=M2_RUN_ID
        )
        self.assertTrue(any("does not match" in e for e in errors), errors)
        errors = check_evidence.validate_metadata(
            m2_metadata(run_id="20261215T090000Z-e03-r01", experiment_id="M2"),
            run_dir_name="20261215T090000Z-e03-r01",
        )
        self.assertTrue(any("does not match" in e for e in errors), errors)

    def test_invalid_m9_and_e09_rejected(self):
        for run_id in (
            "20261215T090000Z-m9-r01",
            "20261215T090000Z-e09-r01",
            "20261215T090000Z-m2-r1",
            "20261215T090000Z-M2-r01",
        ):
            with self.subTest(run_id=run_id):
                self.assertIsNone(check_evidence.experiment_from_run_id(run_id))
                errors = check_evidence.validate_metadata(m2_metadata(run_id=run_id))
                self.assertTrue(any("run_id" in e for e in errors), errors)
        for experiment_id in ("E09", "M9"):
            with self.subTest(experiment_id=experiment_id):
                errors = check_evidence.validate_metadata(
                    m2_metadata(experiment_id=experiment_id)
                )
                self.assertTrue(
                    any("experiment_id" in e for e in errors), errors
                )


class TestSchemaAndCheckerAgree(unittest.TestCase):
    def test_run_id_patterns_and_experiment_enums_agree(self):
        schema = json.loads(
            (REPO / "results" / "metadata.schema.json").read_text(encoding="utf-8")
        )
        schema_re = re.compile(schema["properties"]["run_id"]["pattern"])
        candidates = [
            M2_RUN_ID,
            "20261215T090000Z-m2-r99",
            "20261212T120000Z-e01-r01",
            "20261212T120000Z-e08-r99",
            "20261215T090000Z-m9-r01",
            "20261215T090000Z-e09-r01",
            "20261215T090000Z-e00-r01",
            "20261215T090000Z-m2-r1",
            "20261215T090000Z-M2-r01",
            "20261215T090000Z-m2-r001",
            "not-a-run",
        ]
        for run_id in candidates:
            with self.subTest(run_id=run_id):
                self.assertEqual(
                    bool(schema_re.search(run_id)),
                    bool(check_evidence.RUN_ID_RE.match(run_id)),
                )
        enum = schema["properties"]["experiment_id"]["enum"]
        self.assertEqual(enum, list(check_evidence.EXPERIMENTS))
        self.assertIn("M2", enum)


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def _make_repo(root: Path) -> str:
    """Create a repo with one committed valid M2 run; return the base SHA."""
    root.mkdir(parents=True)
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "test@example.invalid")
    _git(root, "config", "user.name", "Tester")
    (root / "results" / "raw").mkdir(parents=True)
    (root / "results" / "raw" / ".gitkeep").touch()
    write_run(root, M2_RUN_ID, m2_metadata(), {"ping.log": LOG})
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    return subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "HEAD"], text=True
    ).strip()


def _commit_all(root: Path, message: str) -> None:
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", message)


def _policy_exit(root: Path, base: str) -> int:
    with contextlib.redirect_stdout(io.StringIO()):
        return check_evidence_policy.main(["--root", str(root), base])


class TestPolicyM2(unittest.TestCase):
    def test_policy_accepts_new_m2_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            base = _make_repo(root)
            new_run = "20261215T100000Z-m2-r02"
            write_run(
                root, new_run, m2_metadata(run_id=new_run), {"ping.log": LOG}
            )
            _commit_all(root, "new m2 run")
            self.assertEqual(_policy_exit(root, base), 0)

    def test_policy_rejects_tampered_existing_m2_run(self):
        def modify(run_dir: Path) -> None:
            (run_dir / "ping.log").write_text("tampered\n", encoding="utf-8")

        def delete(run_dir: Path) -> None:
            (run_dir / "metadata.json").unlink()

        def add(run_dir: Path) -> None:
            (run_dir / "extra.log").write_text("extra\n", encoding="utf-8")

        for name, mutate in (
            ("modify", modify), ("delete", delete), ("add", add)
        ):
            with self.subTest(mutation=name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / "repo"
                base = _make_repo(root)
                mutate(root / "results" / "raw" / M2_RUN_ID)
                _commit_all(root, name)
                self.assertEqual(_policy_exit(root, base), 1)


class TestCollectorAcceptsM2(unittest.TestCase):
    def test_collector_publishes_m2_run_and_rejects_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            (root / "harness").mkdir(parents=True)
            (root / "tools").mkdir()
            for rel in ("harness/collect_evidence.sh", "tools/check_evidence.py"):
                (root / rel).write_bytes((REPO / rel).read_bytes())
            artifact = root / "src" / "ping.log"
            artifact.parent.mkdir()
            artifact.write_bytes(LOG)
            env = {
                **os.environ,
                "HYPOTHESIS": "H0-baseline",
                "OPERATOR": "tester",
                "PFSENSE_VERSION": "2.7.2",
                "CONFIG_SHA256_FW1": "a" * 64,
                "CONFIG_SHA256_FW2": "b" * 64,
                "SNAPSHOT": "ha-working",
                "GIT_COMMIT": "0123abc",
            }
            env.pop("NOTES", None)
            script = str(root / "harness/collect_evidence.sh")
            result = subprocess.run(
                ["bash", script, "M2", M2_RUN_ID, str(artifact)],
                capture_output=True, text=True, env=env, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            metadata = json.loads(
                (root / "results" / "raw" / M2_RUN_ID / "metadata.json")
                .read_text(encoding="utf-8")
            )
            self.assertEqual(
                (metadata["run_id"], metadata["experiment_id"]),
                (M2_RUN_ID, "M2"),
            )
            mismatch = subprocess.run(
                ["bash", script, "E03", "20261215T100000Z-m2-r02", str(artifact)],
                capture_output=True, text=True, env=env, check=False,
            )
            self.assertNotEqual(mismatch.returncode, 0)


if __name__ == "__main__":
    unittest.main()
