"""Hardening tests for check_hygiene (issue #44). Stdlib unittest only.
Secret fixtures are built by concatenation so this file stays clean."""
import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS_DIR = Path(__file__).resolve().parents[1]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


check_hygiene = _load("check_hygiene")
GH_TOKEN = "gh" + "p_" + "A" * 24


class TestForbiddenPaths(unittest.TestCase):
    def test_case_insensitive_config_variants_banned(self):
        banned = [
            "fw1/CONFIG.XML", "fw1/Config.Xml.Bak",
            "backups/FW1-CONFIG.XML", "backups/fw1-config.xml.bak",
            "backups/FW2-Base.XML", "elsewhere/domain-base.xml",
            "infra/kvm/not-a-template-base.xml",
        ]
        for path in banned:
            self.assertIsNotNone(check_hygiene.forbidden_reason(path), path)

    def test_env_and_vault_variants_banned(self):
        banned = [
            ".ENV", "app/.env.production", "app/.ENV.Staging",
            "app/.env-staging", "secrets.ENV.LOCAL", "VAULT.YAML",
            "infra/ansible/Vault.Yml", "vault.yaml",
        ]
        for path in banned:
            self.assertIsNotNone(check_hygiene.forbidden_reason(path), path)

    def test_domain_templates_and_plain_files_allowed(self):
        allowed = [
            "infra/kvm/domain-fw1.xml", "infra/kvm/domain-fw2.xml",
            "infra/kvm/domain-base.xml", "infra/KVM/Domain-FW3.XML",
            "docs/example-config.md", "tools/check_hygiene.py",
        ]
        for path in allowed:
            self.assertIsNone(check_hygiene.forbidden_reason(path), path)


class TestSecretPatterns(unittest.TestCase):
    def test_github_token_variants_detected(self):
        for suffix in ("p", "o", "u", "s", "r"):
            token = "gh" + suffix + "_" + "A" * 24
            found = check_hygiene.find_secrets(token)
            self.assertIn(f"GitHub token (gh{suffix}_)", found)
        fine = "github" + "_pat_" + "A" * 24
        self.assertIn("GitHub token (github_pat_)", check_hygiene.find_secrets(fine))
        short = "gh" + "p_" + "short"
        self.assertEqual(check_hygiene.find_secrets(short), [])

    def test_aws_slack_and_jwt_detected(self):
        cases = {
            "AWS access key ID": "A" + "SIA" + "B" * 16,
            "Slack token": "x" + "oxb-" + "A" * 16,
            "Slack app token": "x" + "app-" + "A" * 16,
            "JWT": "ey" + "J" + "A" * 12 + "." + "ey" + "J" + "B" * 12
            + "." + "C" * 12,
        }
        for name, token in cases.items():
            self.assertIn(name, check_hygiene.find_secrets(token), name)


class TestDecodingAndFailClosed(unittest.TestCase):
    def test_invalid_utf8_and_utf16_tokens_found(self):
        blobs = [
            b"\xff\xfe " + GH_TOKEN.encode() + b"\xff",
            GH_TOKEN.encode("utf-16-le"),
            GH_TOKEN.encode("utf-16-be"),
        ]
        for blob in blobs:
            text = check_hygiene.decode_bytes(blob)
            self.assertIn("GitHub token (ghp_)", check_hygiene.find_secrets(text))

    def test_check_root_scans_binary_and_utf16_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "results" / "raw").mkdir(parents=True)
            (root / "blob.bin").write_bytes(b"\xff" + GH_TOKEN.encode() + b"\xff")
            (root / "utf16.txt").write_bytes(GH_TOKEN.encode("utf-16-le"))
            errors = check_hygiene.check_root(
                root, tracked=["blob.bin", "utf16.txt"]
            )
            self.assertTrue(any("blob.bin" in e for e in errors), errors)
            self.assertTrue(any("utf16.txt" in e for e in errors), errors)

    def test_git_listing_failures_are_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "results" / "raw").mkdir(parents=True)
            with self.assertRaises(RuntimeError):
                check_hygiene.tracked_files(root)
            errors = check_hygiene.check_root(root)
            self.assertTrue(any("fail closed" in e for e in errors), errors)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(check_hygiene.main([str(root)]), 1)

    def test_missing_git_is_fail_closed(self):
        with (
            mock.patch.object(
                check_hygiene.subprocess,
                "run",
                side_effect=FileNotFoundError("no git"),
            ),
            self.assertRaises(RuntimeError),
        ):
            check_hygiene.tracked_files(Path("."))


if __name__ == "__main__":
    unittest.main()
