"""Hardening tests for tools/check_evidence_policy.py (#49, offline)."""
import contextlib
import importlib.util
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS_DIR = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "test_checks_shared", TOOLS_DIR / "tests" / "test_checks.py"
)
shared = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(shared)
policy = shared.check_evidence_policy
VALID = shared.VALID_RUN_ID
NEW_RUN = "20261213T120000Z-e01-r01"


def _run(root: Path, *args: str, env: dict | None = None) -> int:
    overrides = {
        "EVIDENCE_BASE_REF": "",
        "EVIDENCE_REQUIRE_BASE": "",
        "EVIDENCE_STRICT": "",
        "EVIDENCE_MERGE_BASE": "",
    }
    overrides.update(env or {})
    with mock.patch.dict(os.environ, overrides), \
            contextlib.redirect_stdout(io.StringIO()):
        return policy.main(["--root", str(root), *args])


class TestDestinationAndGitkeepPure(unittest.TestCase):
    def test_copy_and_rename_judged_by_destination(self):
        existing = f"results/raw/{VALID}/copied.log"
        errors = policy.evaluate_changes(
            [("C100", "captures/out.log", existing)], {VALID}, {}
        )
        self.assertTrue(any("existing run" in e for e in errors), errors)
        dest = f"results/raw/{NEW_RUN}/copied.log"
        errors = policy.evaluate_changes(
            [("C100", "captures/out.log", dest)], set(), {NEW_RUN: []}
        )
        self.assertEqual(errors, [])
        into = [("R100", "notes.txt", f"results/raw/{VALID}/moved.log")]
        errors = policy.evaluate_changes(into, {VALID}, {})
        self.assertTrue(any("existing run" in e for e in errors), errors)
        out = [("R100", f"results/raw/{VALID}/a.log", f"results/raw/{NEW_RUN}/a.log")]
        errors = policy.evaluate_changes(out, {VALID}, {})
        self.assertTrue(any("rename of existing" in e for e in errors), errors)

    def test_gitkeep_add_update_ignored_but_delete_fails(self):
        allowed = [
            [("A", "results/raw/.gitkeep", None)],
            [("M", "results/raw/.gitkeep", None)],
            [("A", f"results/raw/{VALID}/.gitkeep", None)],
            [("C100", "notes.txt", "results/raw/.gitkeep")],
        ]
        for changes in allowed:
            self.assertEqual(
                policy.evaluate_changes(changes, {VALID}, {}), [], changes
            )
        errors = policy.evaluate_changes(
            [("D", "results/raw/.gitkeep", None)], set(), {}
        )
        self.assertTrue(errors)


class TestEvidencePolicyHardeningGit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "repo"
        self.base = shared._make_repo(self.root)

    def test_strict_unresolvable_base_fails_closed(self):
        self.assertEqual(_run(self.root, "--strict", "no-such-ref-xyz"), 1)
        self.assertEqual(_run(self.root, "no-such-ref-xyz"), 0)
        self.assertEqual(_run(self.root, "--strict", "0" * 40), 0)
        env = {"EVIDENCE_REQUIRE_BASE": "1"}
        self.assertEqual(_run(self.root, "no-such-ref-xyz", env=env), 1)
        gitkeep = self.root / "results" / "raw" / ".gitkeep"
        gitkeep.write_text("keep\n", encoding="utf-8")
        shared._commit_all(self.root, "gitkeep")
        self.assertEqual(_run(self.root, self.base), 0)

    def test_ls_tree_failure_fails_closed_only_in_strict(self):
        original = policy._git

        def fake(root, *args):
            if args and args[0] == "ls-tree":
                return subprocess.CompletedProcess(args, 128, "", "boom")
            return original(root, *args)

        with mock.patch.object(policy, "_git", fake), \
                contextlib.redirect_stdout(io.StringIO()):
            strict = policy.main(["--root", str(self.root), "--strict", self.base])
            plain = policy.main(["--root", str(self.root), self.base])
        self.assertEqual((strict, plain), (1, 0))

    def test_modify_delete_copy_and_rename_into_existing_fail(self):
        run_dir = self.root / "results" / "raw" / VALID
        (run_dir / "ping.log").write_text("tampered\n", encoding="utf-8")
        shared._commit_all(self.root, "tamper")
        self.assertEqual(_run(self.root, self.base), 1)
        (run_dir / "ping.log").unlink()
        shared._commit_all(self.root, "delete")
        self.assertEqual(_run(self.root, self.base), 1)
        outside = self.root / "outside.log"
        outside.write_text("outside\n", encoding="utf-8")
        shared._commit_all(self.root, "outside")
        (run_dir / "copied.log").write_text("outside\n", encoding="utf-8")
        shared._commit_all(self.root, "copy in")
        self.assertEqual(_run(self.root, self.base), 1)
        shared._git(self.root, "mv", "outside.log", f"results/raw/{VALID}/moved.log")
        shared._commit_all(self.root, "rename in")
        self.assertEqual(_run(self.root, self.base), 1)

    def test_merge_base_pr_semantics_vs_two_dot_push(self):
        def add_run(run_id, experiment_id):
            run_dir = shared.write_run(
                self.root,
                run_id,
                shared.valid_metadata(run_id=run_id, experiment_id=experiment_id),
            )
            (run_dir / "ping.log").write_text("log\n", encoding="utf-8")

        shared._git(self.root, "branch", "-M", "main")
        shared._git(self.root, "checkout", "-qb", "feature")
        add_run(NEW_RUN, "E01")
        shared._commit_all(self.root, "feature run")
        shared._git(self.root, "checkout", "-q", "main")
        add_run("20261214T120000Z-e02-r01", "E02")
        shared._commit_all(self.root, "main run")
        main_tip = subprocess.check_output(
            ["git", "-C", str(self.root), "rev-parse", "HEAD"], text=True
        ).strip()
        shared._git(self.root, "checkout", "-q", "feature")
        # Two-dot vs the advanced main tip sees the main-only run as
        # deleted; three-dot (merge-base) against the PR base does not.
        self.assertEqual(_run(self.root, main_tip), 1)
        self.assertEqual(_run(self.root, "--strict", "--merge-base", main_tip), 0)


if __name__ == "__main__":
    unittest.main()
