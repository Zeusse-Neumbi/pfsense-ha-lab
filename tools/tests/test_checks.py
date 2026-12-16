"""Unit tests for the offline repository checks (stdlib unittest only).

Run: python3 -m unittest discover -s tools/tests -v
"""
import contextlib
import importlib.util
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parents[1]


def _load_tool(name: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


check_evidence = _load_tool("check_evidence")
check_evidence_policy = _load_tool("check_evidence_policy")
check_hygiene = _load_tool("check_hygiene")
check_pr_metadata = _load_tool("check_pr_metadata")

HEX64 = "a" * 64
VALID_RUN_ID = "20261212T120000Z-e03-r01"


def valid_metadata(**overrides):
    data = {
        "run_id": VALID_RUN_ID,
        "experiment_id": "E03",
        "hypothesis": "H1",
        "started_utc": "2026-12-12T12:00:00Z",
        "operator": "tester",
        "git_commit": "0123abc",
        "snapshot": "ha-working",
        "pfsense_version": "2.7.2",
        "config_sha256": {"fw1": HEX64, "fw2": "b" * 64},
        "notes": "",
        "artifacts": [{"path": "ping.log",
                       "sha256": "9b75290f6a6359a2a3471022cbba4b724e45105b313ae8f6c103a2f79e82a857",
                       "bytes": 4}],  # sha256/bytes of the "log\n" fixture
    }
    data.update(overrides)
    return data


def write_run(root: Path, run_id: str, metadata: dict) -> Path:
    run_dir = root / "results" / "raw" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
    )
    # check_evidence now requires non-capture artifacts to be present.
    for artifact in metadata.get("artifacts") or []:
        rel = artifact.get("path") if isinstance(artifact, dict) else None
        if isinstance(rel, str) and rel and "/" not in rel:
            target = run_dir / rel
            if not target.exists():
                target.write_text("log\n", encoding="utf-8")
    return run_dir


class TestCheckEvidence(unittest.TestCase):
    def test_valid_metadata_passes(self):
        self.assertEqual(
            check_evidence.validate_metadata(
                valid_metadata(), run_dir_name=VALID_RUN_ID
            ),
            [],
        )

    def test_additional_properties_allowed(self):
        data = valid_metadata(future_field="anything")
        self.assertEqual(check_evidence.validate_metadata(data), [])

    def test_missing_required_field_fails(self):
        data = valid_metadata()
        del data["hypothesis"]
        errors = check_evidence.validate_metadata(data)
        self.assertTrue(any("hypothesis" in e for e in errors), errors)

    def test_bad_run_id_fails(self):
        errors = check_evidence.validate_metadata(
            valid_metadata(run_id="not-a-run-id")
        )
        self.assertTrue(any("run_id" in e for e in errors), errors)

    def test_experiment_mismatch_with_run_id_fails(self):
        errors = check_evidence.validate_metadata(
            valid_metadata(experiment_id="E01"), run_dir_name=VALID_RUN_ID
        )
        self.assertTrue(any("does not match" in e for e in errors), errors)

    def test_unknown_experiment_fails(self):
        errors = check_evidence.validate_metadata(
            valid_metadata(experiment_id="E09")
        )
        self.assertTrue(any("experiment_id" in e for e in errors), errors)

    def test_bad_config_hash_fails(self):
        errors = check_evidence.validate_metadata(
            valid_metadata(config_sha256={"fw1": "xyz", "fw2": HEX64})
        )
        self.assertTrue(any("config_sha256.fw1" in e for e in errors), errors)

    def test_missing_fw2_hash_fails(self):
        errors = check_evidence.validate_metadata(
            valid_metadata(config_sha256={"fw1": HEX64})
        )
        self.assertTrue(any("fw2" in e for e in errors), errors)

    def test_bad_artifact_hash_and_bytes_fail(self):
        data = valid_metadata(
            artifacts=[{"path": "x.pcap", "sha256": "nope", "bytes": -1}]
        )
        errors = check_evidence.validate_metadata(data)
        self.assertTrue(any("artifacts[0].sha256" in e for e in errors), errors)
        self.assertTrue(any("artifacts[0].bytes" in e for e in errors), errors)

    def test_bad_started_utc_fails(self):
        errors = check_evidence.validate_metadata(
            valid_metadata(started_utc="yesterday-ish")
        )
        self.assertTrue(any("started_utc" in e for e in errors), errors)

    def test_dir_name_must_equal_run_id(self):
        errors = check_evidence.validate_metadata(
            valid_metadata(), run_dir_name="20261212T120000Z-e03-r02"
        )
        self.assertTrue(any("does not equal" in e for e in errors), errors)

    def test_empty_store_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "results" / "raw"
            raw.mkdir(parents=True)
            (raw / ".gitkeep").touch()
            errors, count = check_evidence.check_root(root)
            self.assertEqual(errors, [])
            self.assertEqual(count, 0)

    def test_check_root_valid_and_invalid_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_run(root, VALID_RUN_ID, valid_metadata())
            errors, count = check_evidence.check_root(root)
            self.assertEqual((errors, count), ([], 1))

            write_run(
                root,
                "20261212T130000Z-e01-r01",
                valid_metadata(run_id="20261212T130000Z-e01-r01",
                               experiment_id="E03"),
            )
            errors, count = check_evidence.check_root(root)
            self.assertEqual(count, 2)
            self.assertTrue(any("does not match" in e for e in errors), errors)


class TestCheckEvidencePolicyPure(unittest.TestCase):
    def test_parse_name_status_z_rename(self):
        output = "M\0results/raw/a/metadata.json\0R100\0results/raw/a/x\0results/raw/b/x\0"
        changes = check_evidence_policy.parse_name_status_z(output)
        self.assertEqual(
            changes,
            [
                ("M", "results/raw/a/metadata.json", None),
                ("R100", "results/raw/a/x", "results/raw/b/x"),
            ],
        )

    def test_delete_modify_rename_of_existing_fail(self):
        existing = {VALID_RUN_ID}
        changes = [
            ("D", f"results/raw/{VALID_RUN_ID}/ping.log", None),
            ("M", f"results/raw/{VALID_RUN_ID}/metadata.json", None),
            (
                "R100",
                f"results/raw/{VALID_RUN_ID}/a.log",
                f"results/raw/{VALID_RUN_ID}/b.log",
            ),
        ]
        errors = check_evidence_policy.evaluate_changes(changes, existing, {})
        self.assertEqual(len(errors), 3)

    def test_addition_into_existing_run_fails(self):
        changes = [("A", f"results/raw/{VALID_RUN_ID}/extra.log", None)]
        errors = check_evidence_policy.evaluate_changes(
            changes, {VALID_RUN_ID}, {}
        )
        self.assertTrue(any("existing run" in e for e in errors), errors)

    def test_addition_outside_run_dir_fails(self):
        changes = [("A", "results/raw/stray.txt", None)]
        errors = check_evidence_policy.evaluate_changes(changes, set(), {})
        self.assertTrue(any("new run directory" in e for e in errors), errors)

    def test_new_run_without_metadata_fails(self):
        changes = [("A", f"results/raw/{VALID_RUN_ID}/ping.log", None)]
        errors = check_evidence_policy.evaluate_changes(changes, set(), {})
        self.assertTrue(any("metadata.json" in e for e in errors), errors)

    def test_new_run_with_valid_metadata_passes(self):
        changes = [
            ("A", f"results/raw/{VALID_RUN_ID}/metadata.json", None),
            ("A", f"results/raw/{VALID_RUN_ID}/ping.log", None),
        ]
        errors = check_evidence_policy.evaluate_changes(
            changes, set(), {VALID_RUN_ID: []}
        )
        self.assertEqual(errors, [])


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def _make_repo(root: Path) -> str:
    """Create a repo with one committed valid run; return the base SHA."""
    root.mkdir(parents=True)
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "test@example.invalid")
    _git(root, "config", "user.name", "Tester")
    (root / "results" / "raw").mkdir(parents=True)
    (root / "results" / "raw" / ".gitkeep").touch()
    run_dir = write_run(root, VALID_RUN_ID, valid_metadata())
    (run_dir / "ping.log").write_text("log\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    return subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "HEAD"], text=True
    ).strip()


def _commit_all(root: Path, message: str) -> None:
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", message)


class TestCheckEvidencePolicyGit(unittest.TestCase):
    def _policy_exit(self, root: Path, base: str) -> int:
        with contextlib.redirect_stdout(io.StringIO()):
            return check_evidence_policy.main(["--root", str(root), base])

    def test_modifying_existing_run_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            base = _make_repo(root)
            run_dir = root / "results" / "raw" / VALID_RUN_ID
            (run_dir / "ping.log").write_text("tampered\n", encoding="utf-8")
            _commit_all(root, "tamper")
            self.assertEqual(self._policy_exit(root, base), 1)

    def test_deleting_existing_run_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            base = _make_repo(root)
            run_dir = root / "results" / "raw" / VALID_RUN_ID
            (run_dir / "metadata.json").unlink()
            _commit_all(root, "delete")
            self.assertEqual(self._policy_exit(root, base), 1)

    def test_adding_new_valid_run_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            base = _make_repo(root)
            new_run = "20261213T120000Z-e01-r01"
            write_run(
                root,
                new_run,
                valid_metadata(run_id=new_run, experiment_id="E01"),
            )
            _commit_all(root, "new run")
            self.assertEqual(self._policy_exit(root, base), 0)

    def test_adding_new_run_with_invalid_metadata_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            base = _make_repo(root)
            new_run = "20261213T120000Z-e01-r01"
            write_run(root, new_run, valid_metadata(run_id=new_run,
                                                     experiment_id="E02"))
            _commit_all(root, "bad run")
            self.assertEqual(self._policy_exit(root, base), 1)

    def test_no_base_ref_skips_gracefully(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            _make_repo(root)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(
                    check_evidence_policy.main(["--root", str(root)]), 0
                )
                self.assertEqual(
                    check_evidence_policy.main(
                        ["--root", str(root), "0" * 40]
                    ),
                    0,
                )


class TestCheckHygiene(unittest.TestCase):
    def test_forbidden_paths(self):
        forbidden = [
            "fw1/config.xml",
            "fw1/config.xml.bak",
            "images/disk.qcow2",
            "iso/pfSense.iso",
            "disk.img",
            "vm.vdi",
            "vm.vmdk",
            "results/raw/x/capture.pcap",
            "results/raw/x/capture.PCAPNG",
            "infra/ansible/vault.yml",
            ".env",
            "infra/docker/.env",
            "secrets.env.local",
        ]
        for path in forbidden:
            self.assertIsNotNone(
                check_hygiene.forbidden_reason(path), path
            )

    def test_allowed_paths(self):
        allowed = [
            "README.md",
            "tools/check_hygiene.py",
            "results/raw/.gitkeep",
            "results/metadata.schema.json",
            "infra/ansible/inventory.example.ini",
            "docs/en/06-evidence-policy.md",
        ]
        for path in allowed:
            self.assertIsNone(check_hygiene.forbidden_reason(path), path)

    def test_secret_patterns_detected(self):
        # Built by concatenation so this test file does not itself contain
        # a token/key literal that check_hygiene would flag.
        gh_token = "gh" + "p_" + "A" * 36
        aws_key = "AK" + "IA" + "B" * 16
        private_key = "-----BEGIN " + "RSA PRIVATE KEY-----"
        self.assertIn("GitHub token (ghp_)", check_hygiene.find_secrets(gh_token))
        self.assertIn("AWS access key ID", check_hygiene.find_secrets(aws_key))
        self.assertIn(
            "private key block", check_hygiene.find_secrets(private_key)
        )

    def test_clean_text_has_no_secrets(self):
        text = "config.xml hashes only; see docs/en/06-evidence-policy.md\n"
        self.assertEqual(check_hygiene.find_secrets(text), [])

    def test_check_root_requires_results_raw_and_flags_tracked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            errors = check_hygiene.check_root(root, tracked=[])
            self.assertTrue(any("results/raw" in e for e in errors), errors)

            (root / "results" / "raw").mkdir(parents=True)
            (root / "notes.txt").write_text(
                "token: " + "gh" + "p_" + "Z" * 30 + "\n", encoding="utf-8"
            )
            errors = check_hygiene.check_root(
                root, tracked=["notes.txt", "disk.qcow2", "README.md"]
            )
            self.assertTrue(any("disk.qcow2" in e for e in errors), errors)
            self.assertTrue(any("notes.txt" in e for e in errors), errors)


class TestCheckPrMetadata(unittest.TestCase):
    VALID_BODY = (
        "## Linked issue\n\nCloses #3\n\n"
        "## Summary\n\nDo the thing.\n\n"
        "## Verification\n\n`make check` passes.\n"
    )

    def test_valid_pr_passes(self):
        self.assertEqual(
            check_pr_metadata.validate(
                "chore(ci): enforce PR workflow", self.VALID_BODY
            ),
            [],
        )

    def test_scoped_and_experiment_titles_pass(self):
        for title in (
            "feat(harness): add steady-state gate",
            "experiment(e03): protocolise power-off failover",
            "docs: fix address table",
        ):
            self.assertEqual(
                check_pr_metadata.validate(title, self.VALID_BODY), [], title
            )

    def test_non_conventional_title_fails(self):
        errors = check_pr_metadata.validate("updated stuff", self.VALID_BODY)
        self.assertTrue(any("conventional" in e for e in errors), errors)

    def test_missing_linked_issue_fails(self):
        body = "## Summary\n\nx\n\n## Verification\n\ny\n"
        errors = check_pr_metadata.validate("fix: x", body)
        self.assertTrue(any("linked issue" in e for e in errors), errors)

    def test_missing_sections_fail(self):
        errors = check_pr_metadata.validate("fix: x", "Closes #9 and done.")
        self.assertTrue(any("Summary" in e for e in errors), errors)
        self.assertTrue(any("Verification" in e for e in errors), errors)

    def test_empty_title_and_body_fail(self):
        errors = check_pr_metadata.validate(None, None)
        self.assertGreaterEqual(len(errors), 2)


if __name__ == "__main__":
    unittest.main()
