"""Issue #48 tests: streaming hashes, symlink/containment rejection.
Run: python3 -m unittest discover -s tools/tests -v
"""
import hashlib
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


ce = _load_tool("check_evidence")
RUN_ID = "20261212T120000Z-e03-r01"
LOG = b"log\n"
LOG_SHA = hashlib.sha256(LOG).hexdigest()


def meta(**overrides):
    data = {
        "run_id": RUN_ID, "experiment_id": "E03", "hypothesis": "H1",
        "started_utc": "2026-12-12T12:00:00Z", "operator": "tester",
        "git_commit": "0123abc", "snapshot": "ha-working", "pfsense_version": "2.7.2",
        "config_sha256": {"fw1": "a" * 64, "fw2": "b" * 64}, "notes": "",
        "artifacts": [{"path": "ping.log", "sha256": LOG_SHA, "bytes": len(LOG)}],
    }
    data.update(overrides)
    return data


def write_run(run_dir: Path, metadata: dict, files: dict | None = None) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "metadata.json").write_text(json.dumps(metadata) + "\n", encoding="utf-8")
    for rel, content in (files or {}).items():
        target = run_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return run_dir


def run_dir_of(root: Path) -> Path:
    return root / "results" / "raw" / RUN_ID


class _ShortReader:
    def __init__(self, data: bytes):
        self._buf = io.BytesIO(data)

    def read(self, _size: int = -1) -> bytes:
        return self._buf.read(3)


class TestStreamingHash(unittest.TestCase):
    def test_chunk_boundaries_short_reads_and_file_equivalence(self):
        chunk = ce._STREAM_CHUNK_SIZE
        self.assertEqual(chunk, 1024 * 1024)
        for size in (0, 1, chunk - 1, chunk, chunk + 1):
            data = b"x" * size
            with self.subTest(size=size):
                self.assertEqual(ce._sha256_and_size_from_stream(io.BytesIO(data)),
                                 (hashlib.sha256(data).hexdigest(), size))
        data = b"0123456789abcdef" * 100000  # > 1 chunk
        self.assertEqual(ce._sha256_and_size_from_stream(_ShortReader(data[:999])),
                         (hashlib.sha256(data[:999]).hexdigest(), 999))
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "big.log"
            target.write_bytes(data)
            self.assertEqual(ce._sha256_and_size_of_file(target),
                             (hashlib.sha256(data).hexdigest(), len(data)))

    def test_file_hash_and_bytes_mismatch_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad = meta(artifacts=[{"path": "ping.log", "sha256": "0" * 64, "bytes": 999}])
            run_dir = write_run(run_dir_of(root), bad, {"ping.log": LOG})
            errors = ce.validate_metadata_file(run_dir / "metadata.json", run_dir_name=RUN_ID)
            self.assertTrue(any("artifacts[0].sha256" in e and "does not match" in e
                                for e in errors), errors)
            self.assertTrue(any("artifacts[0].bytes" in e and "does not match" in e
                                for e in errors), errors)
            write_run(run_dir, meta(), {"ping.log": LOG})
            self.assertEqual(ce.check_root(root), ([], 1))


class TestContainment(unittest.TestCase):
    def _symlink(self, target: Path, link: Path) -> None:
        try:
            link.symlink_to(target, target_is_directory=target.is_dir())
        except OSError:
            self.skipTest("symlinks unavailable")

    def _file_errors(self, run_dir: Path) -> list[str]:
        return ce.validate_metadata_file(run_dir / "metadata.json", run_dir_name=RUN_ID)

    def assert_no_leak(self, errors, *secrets: str) -> None:
        joined = "\n".join(errors)
        for secret in secrets:
            self.assertNotIn(secret, joined)

    def test_symlink_artifact_rejected_without_leak(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = root / "outside-secret.txt"
            outside.write_bytes(b"secret\n")
            run_dir = write_run(run_dir_of(root), meta())
            self._symlink(outside, run_dir / "ping.log")
            errors = self._file_errors(run_dir)
            self.assertTrue(any("artifacts[0]" in e and "symlink" in e for e in errors), errors)
            self.assert_no_leak(errors, str(outside), outside.name,
                                hashlib.sha256(b"secret\n").hexdigest())

    def test_traversal_absolute_and_symlinked_dir_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = root / "outside-secret.txt"
            outside.write_bytes(b"secret\n")
            outside_dir = root / "elsewhere"
            outside_dir.mkdir()
            (outside_dir / "ping.log").write_bytes(LOG)
            outside_sha = hashlib.sha256(b"secret\n").hexdigest()
            run_dir = write_run(run_dir_of(root), meta())
            self._symlink(outside_dir, run_dir / "sub")
            cases = [("../outside-secret.txt", "path"), ("..\\outside-secret.txt", "path"),
                     (str(outside), "path"), ("sub/../../outside-secret.txt", "path"),
                     ("sub/ping.log", "escapes")]
            for rel, needle in cases:
                with self.subTest(rel=rel):
                    write_run(run_dir, meta(artifacts=[{"path": rel, "sha256": LOG_SHA}]))
                    errors = self._file_errors(run_dir)
                    self.assertTrue(any("artifacts[0]" in e and needle in e
                                        for e in errors), errors)
                    self.assert_no_leak(errors, str(outside), outside.name, outside_sha,
                                        str(outside_dir), "elsewhere")

    def test_symlink_metadata_rejected_without_leak(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = root / "outside-metadata.json"
            outside.write_text(json.dumps(meta()) + "\n", encoding="utf-8")
            run_dir = write_run(run_dir_of(root), meta(), {"ping.log": LOG})
            (run_dir / "metadata.json").unlink()
            self._symlink(outside, run_dir / "metadata.json")
            for errors in (self._file_errors(run_dir), ce.check_root(root)[0]):
                self.assertTrue(any("symlink" in e for e in errors), errors)
                self.assert_no_leak(errors, str(outside), outside.name)

    def test_symlink_run_dir_rejected_without_leak(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside_run = root / "elsewhere" / RUN_ID
            write_run(outside_run, meta(), {"ping.log": LOG})
            raw = root / "results" / "raw"
            raw.mkdir(parents=True)
            self._symlink(outside_run, raw / RUN_ID)
            errors, count = ce.check_root(root)
            self.assertEqual(count, 1)
            self.assertTrue(any("run directory" in e and "symlink" in e for e in errors), errors)
            self.assert_no_leak(errors, str(outside_run), "elsewhere")
            self.assertTrue(any("symlink" in e for e in self._file_errors(raw / RUN_ID)), errors)

    def test_absent_capture_allowed_and_pure_validate_skips_fs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            metadata = meta(artifacts=[{"path": "ping.log", "sha256": LOG_SHA, "bytes": len(LOG)},
                                       {"path": "capture.PCAPNG", "sha256": "d" * 64}])
            write_run(run_dir_of(root), metadata, {"ping.log": LOG})
            self.assertEqual(ce.check_root(root), ([], 1))
            self.assertEqual(ce.validate_metadata(metadata), [])


class TestGitBlob(unittest.TestCase):
    def test_git_blob_streamed_when_file_absent_on_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()

            def git(*args: str) -> None:
                subprocess.run(["git", "-C", str(root), *args], check=True,
                               capture_output=True, text=True)

            git("init", "-q")
            git("config", "user.email", "test@example.invalid")
            git("config", "user.name", "Tester")
            blob = b"blob-data\n" * 5000
            blob_sha = hashlib.sha256(blob).hexdigest()
            metadata = meta(artifacts=[{"path": "ping.log", "sha256": blob_sha, "bytes": len(blob)},
                                       {"path": "capture.pcap", "sha256": blob_sha, "bytes": len(blob)}])
            run_dir = write_run(run_dir_of(root), metadata, {"ping.log": blob, "capture.pcap": blob})
            git("add", "-A")
            git("commit", "-qm", "run")
            (run_dir / "ping.log").unlink()
            (run_dir / "capture.pcap").unlink()
            self.assertEqual(ce._git_blob_sha256_and_size(run_dir, "ping.log"), (blob_sha, len(blob)))
            self.assertIsNone(ce._git_blob_sha256_and_size(run_dir, "absent.log"))
            self.assertEqual(ce.check_root(root), ([], 1))
            write_run(run_dir, meta(artifacts=[{"path": "ping.log", "sha256": "0" * 64}]))
            errors = ce.validate_metadata_file(run_dir / "metadata.json", run_dir_name=RUN_ID)
            self.assertTrue(any("sha256" in e and "does not match" in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
