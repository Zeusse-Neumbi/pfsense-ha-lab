"""Offline tests for harness/collect_evidence.sh (stdlib unittest only)."""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
RUN = "20261212T120000Z-e03-r01"
PING = b"ping\n"


class TestCollectEvidence(unittest.TestCase):
    def _workspace(self, tmp: Path):
        root = Path(tmp) / "repo"
        (root / "harness").mkdir(parents=True)
        (root / "tools").mkdir()
        for rel in ["harness/collect_evidence.sh", "tools/check_evidence.py"]:
            shutil.copyfile(REPO / rel, root / rel)
        ping = root / "src/ping.log"
        ping.parent.mkdir()
        ping.write_bytes(PING)
        ping.chmod(0o644)
        env = {**os.environ, "HYPOTHESIS": "H1", "OPERATOR": "tester",
               "PFSENSE_VERSION": "2.7.2", "CONFIG_SHA256_FW1": "a" * 64,
               "CONFIG_SHA256_FW2": "b" * 64, "SNAPSHOT": "ha-working",
               "GIT_COMMIT": "0123abc"}
        env.pop("NOTES", None)
        return root, ping, env

    def _run(self, root: Path, env: dict, *args) -> subprocess.CompletedProcess:
        cmd = ["bash", str(root / "harness/collect_evidence.sh"), *args]
        return subprocess.run(cmd, capture_output=True, text=True, env=env, check=False)

    def _staging(self, root: Path) -> list[Path]:
        results = root / "results"
        return list(results.glob(".*.tmp-*")) if results.is_dir() else []

    def _publication_helper(self) -> str:
        script = (REPO / "harness/collect_evidence.sh").read_text(encoding="utf-8")
        start = script.index('python3 - "$STAGING" "$DEST"')
        start = script.index("<<'PY'\n", start) + len("<<'PY'\n")
        return script[start:script.index("\nPY\n", start)]

    def _run_helper(self, code: str, src: Path, dst: Path) -> None:
        argv = sys.argv
        sys.argv = ["-", str(src), str(dst)]
        try:
            exec(compile(code, "collect_evidence_publication", "exec"), {})  # noqa: S102
        finally:
            sys.argv = argv

    def test_new_run_publishes_validated_private_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, ping, env = self._workspace(Path(tmp))
            result = self._run(root, env, "E03", RUN, str(ping))
            out = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, out)
            dest = root / "results/raw" / RUN
            meta = json.loads((dest / "metadata.json").read_text(encoding="utf-8"))
            self.assertEqual((meta["run_id"], meta["experiment_id"]), (RUN, "E03"))
            self.assertEqual(meta["artifacts"], [{
                "path": "ping.log", "bytes": len(PING),
                "sha256": hashlib.sha256(PING).hexdigest()}])
            self.assertEqual((dest / "ping.log").read_bytes(), PING)
            for path, mode in [(dest, 0o700), (dest / "ping.log", 0o600), (dest / "metadata.json", 0o600)]:
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), mode, path)
            self.assertEqual([p.name for p in (root / "results/raw").iterdir()], [RUN])
            self.assertEqual(self._staging(root), [])
            check = subprocess.run(["python3", str(root / "tools/check_evidence.py"), str(root)], capture_output=True, text=True, check=False)
            self.assertEqual(check.returncode, 0, check.stdout + check.stderr)

    def test_optional_fault_and_carp_profile_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, ping, env = self._workspace(Path(tmp))
            run = "20261212T120000Z-e05-r01"
            result = self._run(root, {**env, "FAULT": "lan-down", "CARP_PROFILE": "B"},
                               "E05", run, str(ping))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            meta = json.loads((root / "results/raw" / run / "metadata.json").read_text(encoding="utf-8"))
            self.assertEqual((meta["fault"], meta["carp_profile"]), ("lan-down", "B"))
            # No optional variables set -> fields are absent.
            result = self._run(root, env, "E03", RUN, str(ping))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            meta = json.loads((root / "results/raw" / RUN / "metadata.json").read_text(encoding="utf-8"))
            self.assertNotIn("fault", meta)
            self.assertNotIn("carp_profile", meta)

    def test_refuses_existing_run_and_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, ping, env = self._workspace(Path(tmp))
            dest = root / "results/raw" / RUN
            dest.mkdir(parents=True)
            (dest / "keep.txt").write_text("keep\n", encoding="utf-8")
            result = self._run(root, env, "E03", RUN, str(ping))
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual((dest / "keep.txt").read_text(encoding="utf-8"), "keep\n")
            self.assertFalse((dest / "metadata.json").exists())
            run2 = "20261212T120000Z-e03-r02"
            target = root / "elsewhere"
            target.mkdir()
            (root / "results/raw" / run2).symlink_to(target, target_is_directory=True)
            result = self._run(root, env, "E03", run2, str(ping))
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(list(target.iterdir()), [])
            self.assertEqual(self._staging(root), [])

    def test_missing_or_unsafe_run_id_publishes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, ping, env = self._workspace(Path(tmp))
            cases = [(["E03"],), (["E03", RUN]), (["E03", "../evil", str(ping)]),
                     (["E03", f"{RUN}/evil", str(ping)]), (["E01", RUN, str(ping)]),
                     (["E03", "not-a-run", str(ping)])]
            for args in cases:
                with self.subTest(args=args):
                    result = self._run(root, env, *args[0])
                    self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertFalse((root / "results/raw" / RUN).exists())
                    self.assertEqual(self._staging(root), [])

    def test_validation_failure_leaves_no_run_and_is_retryable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, ping, env = self._workspace(Path(tmp))
            dest = root / "results/raw" / RUN
            cases = [({**env, "CONFIG_SHA256_FW1": "xyz"}, ["E03", RUN, str(ping)]),
                     (env, ["E03", RUN, str(root / "src/capture.pcap")]),
                     (env, ["E03", "20261312T120000Z-e03-r01", str(ping)])]
            for case_env, args in cases:
                with self.subTest(args=args):
                    result = self._run(root, case_env, *args)
                    self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertFalse(dest.exists())
                    self.assertEqual(self._staging(root), [])
            result = self._run(root, env, "E03", RUN, str(ping))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((dest / "metadata.json").is_file())

    def test_publication_helper_refuses_existing_destinations(self):
        code = self._publication_helper()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            dir_dest = base / "dir-dest"
            dir_dest.mkdir()
            (dir_dest / "keep.txt").write_text("keep\n", encoding="utf-8")
            file_dest = base / "file-dest"
            file_dest.write_text("keep\n", encoding="utf-8")
            link_target = base / "link-target"
            link_target.mkdir()
            link_dest = base / "link-dest"
            link_dest.symlink_to(link_target, target_is_directory=True)
            dangling = base / "dangling-dest"
            dangling.symlink_to(base / "missing", target_is_directory=True)
            for index, dst in enumerate([dir_dest, file_dest, link_dest, dangling]):
                with self.subTest(dst=dst.name):
                    src = base / f"stage-{index}"
                    src.mkdir()
                    (src / "metadata.json").write_text("{}\n", encoding="utf-8")
                    with self.assertRaises(SystemExit) as caught:
                        self._run_helper(code, src, dst)
                    self.assertNotEqual(caught.exception.code, 0)
                    self.assertTrue((src / "metadata.json").is_file(), "staging retained")
            self.assertEqual((dir_dest / "keep.txt").read_text(encoding="utf-8"), "keep\n")
            self.assertFalse((dir_dest / "metadata.json").exists())
            self.assertEqual(file_dest.read_text(encoding="utf-8"), "keep\n")
            self.assertEqual(list(link_target.iterdir()), [])
            self.assertTrue(dangling.is_symlink())

    def test_concurrent_collectors_same_run_only_one_publishes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, ping, env = self._workspace(Path(tmp))
            cmd = ["bash", str(root / "harness/collect_evidence.sh"), "E03", RUN, str(ping)]
            procs = [subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env) for _ in range(2)]
            pairs = [(proc.returncode, out) for proc, (out, _err) in zip(procs, [p.communicate() for p in procs])]
            self.assertEqual(sum(rc == 0 for rc, _out in pairs), 1, pairs)
            loser_out = next(out for rc, out in pairs if rc != 0)
            self.assertNotIn("metadata written", loser_out)
            dest = root / "results/raw" / RUN
            self.assertEqual(sorted(p.name for p in dest.iterdir()), ["metadata.json", "ping.log"])
            self.assertEqual(self._staging(root), [])

    def test_symlinked_raw_parent_containment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, ping, env = self._workspace(Path(tmp))
            existing = root / "vault/20261211T120000Z-e03-r01"
            existing.mkdir(parents=True)
            (existing / "metadata.json").write_text("{}\n", encoding="utf-8")
            (root / "results").mkdir()
            (root / "results/raw").symlink_to(existing, target_is_directory=True)
            result = self._run(root, env, "E03", RUN, str(ping))
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual([p.name for p in existing.iterdir()], ["metadata.json"])
            self.assertEqual(self._staging(root), [])
        with tempfile.TemporaryDirectory() as tmp:
            root, ping, env = self._workspace(Path(tmp))
            elsewhere = root / "elsewhere/rawstore"
            elsewhere.mkdir(parents=True)
            (root / "results").mkdir()
            (root / "results/raw").symlink_to(elsewhere, target_is_directory=True)
            result = self._run(root, env, "E03", RUN, str(ping))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((elsewhere / RUN / "metadata.json").is_file())
            self.assertEqual([p.name for p in elsewhere.iterdir()], [RUN])
            self.assertEqual(self._staging(root), [])


if __name__ == "__main__":
    unittest.main()
