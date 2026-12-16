"""Unit tests for tools/check_pr_size.py (stdlib unittest, temp git repos)."""
import contextlib
import importlib.util
import io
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


check_pr_size = _load_tool("check_pr_size")


class TestCheckPrSize(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "repo"
        self.root.mkdir()
        self._git("init", "-q")
        self._git("config", "user.email", "test@example.invalid")
        self._git("config", "user.name", "Tester")
        self._write_lines("base.txt", 2)
        self._commit("base")
        self.base = self._head()

    def _git(self, *args):
        subprocess.run(
            ["git", "-C", str(self.root), *args],
            check=True,
            capture_output=True,
            text=True,
        )

    def _head(self):
        return subprocess.check_output(
            ["git", "-C", str(self.root), "rev-parse", "HEAD"], text=True
        ).strip()

    def _write_lines(self, name, count):
        text = "".join(f"line {i}\n" for i in range(count))
        (self.root / name).write_text(text, encoding="utf-8")

    def _commit(self, message):
        self._git("add", "-A")
        self._git("commit", "-qm", message)

    def _run(self, base, max_lines):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = check_pr_size.main(
                ["--root", str(self.root), "--base", base, "--max", str(max_lines)]
            )
        return code, out.getvalue() + err.getvalue()

    def test_under_limit_passes(self):
        self._write_lines("small.txt", 3)
        self._commit("small")
        code, output = self._run(self.base, 5)
        self.assertEqual(code, 0, output)
        self.assertIn("check-pr-size: OK (3/5 changed lines across 1 files)", output)

    def test_exact_max_passes(self):
        self._write_lines("exact.txt", 5)
        self._commit("exact")
        code, output = self._run(self.base, 5)
        self.assertEqual(code, 0, output)
        self.assertIn("OK (5/5", output)

    def test_over_max_fails_and_lists_offender(self):
        self._write_lines("big.txt", 6)
        self._commit("big")
        code, output = self._run(self.base, 5)
        self.assertEqual(code, 1, output)
        self.assertIn("FAILED (6/5", output)
        self.assertIn("big.txt: 6", output)

    def test_deletions_are_counted(self):
        self._write_lines("base.txt", 1)  # deletes 1 of the 2 base lines
        self._commit("shrink")
        code, output = self._run(self.base, 0)
        self.assertEqual(code, 1, output)
        self.assertIn("FAILED (1/0", output)
        self.assertIn("base.txt: 1", output)

    def test_gitattributes_binary_cannot_hide_py_lines(self):
        (self.root / ".gitattributes").write_text("*.py binary\n", encoding="utf-8")
        self._write_lines("code.py", 6)
        self._commit("attribute evasion")
        code, output = self._run(self.base, 5)
        self.assertEqual(code, 1, output)
        self.assertIn("code.py: 6", output)

    def test_invalid_ref_fails_clearly(self):
        code, output = self._run("no-such-ref", 500)
        self.assertEqual(code, 1, output)
        self.assertIn("no-such-ref", output)
        self.assertIn("FAILED", output)


if __name__ == "__main__":
    unittest.main()
