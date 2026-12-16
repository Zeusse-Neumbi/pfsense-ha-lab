"""Tests for recursive i18n pairing and domain XML structure (offline)."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parents[1]
ROOT = TOOLS_DIR.parent


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


check_i18n = _load("check_i18n")
check_repo = _load("check_repo")

# Mutated copies are written to temp dirs; the repo template is never modified.
VALID_XML = (ROOT / "infra" / "kvm" / "domain-fw1.xml").read_text(encoding="utf-8")


def _minimal_root(root: Path) -> None:
    for pair in check_i18n.REQUIRED_PAIRS:
        for rel in pair:
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x\n", encoding="utf-8")
    (root / "docs" / "en").mkdir(parents=True)
    (root / "docs" / "fr").mkdir(parents=True)
    (root / "experiments").mkdir(parents=True)


def _write_xml(directory: Path, text: str) -> Path:
    path = directory / "domain-fw1.xml"
    path.write_text(text, encoding="utf-8")
    return path


class TestI18nRecursive(unittest.TestCase):
    def test_real_repo_passes_both_checks(self):
        self.assertEqual(check_i18n.check_root(ROOT), [])
        self.assertEqual(check_repo.check_root(ROOT), [])

    def test_nested_infra_orphan_then_pair_and_hidden_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_root(root)
            nested = root / "infra" / "kvm" / "golden"
            nested.mkdir(parents=True)
            (nested / "README.en.md").write_text("x\n", encoding="utf-8")
            errors = check_i18n.check_root(root)
            self.assertTrue(
                any("infra/kvm/golden/README.en.md" in e for e in errors), errors
            )
            (nested / "README.fr.md").write_text("x\n", encoding="utf-8")
            hidden = root / "infra" / ".git"
            hidden.mkdir(parents=True)
            (hidden / "README.en.md").write_text("x\n", encoding="utf-8")
            self.assertEqual(check_i18n.check_root(root), [])

    def test_missing_required_pair_both_deleted_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_root(root)
            (root / "report" / "main.en.md").unlink()
            (root / "report" / "main.fr.md").unlink()
            errors = check_i18n.check_root(root)
            self.assertTrue(any("required pair" in e for e in errors), errors)


class TestDomainXmlStructure(unittest.TestCase):
    def test_real_templates_and_valid_temp_pass(self):
        for name in ("domain-fw1.xml", "domain-fw2.xml"):
            path = ROOT / "infra" / "kvm" / name
            self.assertEqual(check_repo.validate_domain_xml(path), [], name)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(check_repo.validate_domain_xml(_write_xml(Path(tmp), VALID_XML)), [])

    def test_structural_mutations_fail(self):
        cases = [
            ("name", "<name>fw1</name>", "<name>fw9</name>", "domain name"),
            ("bridge order", "bridge='br-cloud'", "bridge='br-lan'", "interface 1 bridge"),
            ("interface type", "type='bridge'", "type='macvtap'", "type 'bridge'"),
            ("mac", "52:54:00:20:01:01", "52:54:00:20:01:02", "interface 1 MAC"),
            ("nic slot", "slot='4'", "slot='9'", "bus 0 slot 4"),
            ("disk slot", "slot='7'", "slot='8'", "virtio disk"),
            ("serial", "<serial type='pty'/>", "", "serial"),
            ("malformed", "</domain>", "", "malformed"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for label, old, new, needle in cases:
                with self.subTest(label=label):
                    mutated = VALID_XML.replace(old, new, 1)
                    errors = check_repo.validate_domain_xml(_write_xml(Path(tmp), mutated))
                    self.assertTrue(any(needle in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
