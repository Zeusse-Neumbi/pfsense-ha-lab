"""Offline tests for pfrestore hardening (fake requests sessions, no network)."""
import contextlib
import importlib.util
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("pfrestore", ROOT / "infra/kvm/provision/pfrestore.py")
pfrestore = importlib.util.module_from_spec(spec)
sys.modules["pfrestore"] = pfrestore
spec.loader.exec_module(pfrestore)
BASE = "https://10.10.20.252"
XML = b'<?xml version="1.0"?><pfsense><system><hostname>fw1</hostname></system></pfsense>'
OTHER = b'<?xml version="1.0"?><pfsense><system><hostname>fw2</hostname></system></pfsense>'
REBOOT = "The firewall configuration has been changed. The firewall is now rebooting."


class FakeResponse:
    def __init__(self, text="", *, content=None, status_code=200, headers=None, url=""):
        self.text, self.status_code, self.headers, self.url = text, status_code, headers or {}, url
        self.content = text.encode() if content is None else content
    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def csrf(token="tok"):
    return FakeResponse(f'<input name="__csrf_magic" value="{token}">')


class FakeSession:
    def __init__(self, gets=(), posts=()):
        self.verify = True
        self.gets, self.posts, self.calls = list(gets), list(posts), []
    def _next(self, method, queue, url, data, kw):
        self.calls.append((method, url, kw, data))
        resp = queue.pop(0)
        resp.url = url
        return resp
    def get(self, url, **kw):
        return self._next("GET", self.gets, url, None, kw)
    def post(self, url, data=None, **kw):
        return self._next("POST", self.posts, url, data, kw)


def fake_requests(session):
    module = mock.MagicMock()
    module.RequestException = type("RequestException", (Exception,), {})
    module.Session = lambda: session
    return module


def ca_file(tmp, name="ca.pem"):
    path = Path(tmp) / name
    path.write_text("bundle\n", encoding="utf-8")
    return path


def main_session(restore_text, download=XML):
    return FakeSession([csrf("t1"), csrf("t2"), csrf("t3")],
                       [FakeResponse("welcome"), FakeResponse(restore_text), FakeResponse(content=download)])


class TestClassify(unittest.TestCase):
    def test_classification_table(self):
        cases = [
            ("The configuration could not be restored (file upload error).", "error"), ("Configuration was not restored.", "error"),
            ("Restore unsuccessful.", "error"), (REBOOT, "success"), ("The firewall is now rebooting.", "ambiguous"),
            ("Configuration restored successfully.", "success"), ("The configuration was restored.", "success"),
            ("Restore successful.", "success"), ("Done", "ambiguous"),
        ]
        for text, expected in cases:
            got = pfrestore.classify_restore_response(f"<p>{text}</p>", 200)[0]
            self.assertEqual(got, expected, text)
        self.assertEqual(pfrestore.classify_restore_response(REBOOT, 500)[0], "error")
        self.assertEqual(pfrestore.classify_restore_response('<input name="usernamefld">', 200)[0], "error")


class TestCaPrecedence(unittest.TestCase):
    def test_flag_wins_over_env_file_or_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            flag, env = ca_file(tmp, "flag.pem"), ca_file(tmp, "env.pem")
            ca_dir = Path(tmp) / "ca-dir"
            ca_dir.mkdir()
            for chosen in (flag, ca_dir):
                self.assertEqual(pfrestore.resolve_ca_verify(chosen, {"REQUESTS_CA_BUNDLE": str(env)}), str(chosen))
            self.assertEqual(pfrestore.resolve_ca_verify(flag, {"REQUESTS_CA_BUNDLE": "/nonexistent"}), str(flag))

    def test_env_used_when_flag_omitted_and_invalid_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            env, curl = ca_file(tmp), ca_file(tmp, "curl.pem")
            ca_dir = Path(tmp) / "ca"
            ca_dir.mkdir()
            self.assertEqual(pfrestore.resolve_ca_verify(None, {"REQUESTS_CA_BUNDLE": str(env)}), str(env))
            self.assertEqual(pfrestore.resolve_ca_verify(None, {"REQUESTS_CA_BUNDLE": "", "CURL_CA_BUNDLE": str(curl)}), str(curl))
            self.assertEqual(pfrestore.env_ca_bundle({"CURL_CA_BUNDLE": str(ca_dir)}), str(ca_dir))
            self.assertIs(pfrestore.resolve_ca_verify(None, {}), False)
            for bad in ({"REQUESTS_CA_BUNDLE": "/nonexistent"}, {"REQUESTS_CA_BUNDLE": "/nonexistent", "CURL_CA_BUNDLE": str(env)}):
                with self.assertRaises(ValueError):
                    pfrestore.resolve_ca_verify(None, bad)


class TestOriginAndReadback(unittest.TestCase):
    def test_same_origin_https_only(self):
        for url in ("https://10.10.20.252/x", "https://10.10.20.252:443/x"):
            self.assertTrue(pfrestore._same_origin_https(url, BASE), url)
        for url in ("https://evil.example/x", "https://10.10.20.253/x", "http://10.10.20.252/x", "https://10.10.20.252:8443/x", "https://user@10.10.20.252/x"):
            self.assertFalse(pfrestore._same_origin_https(url, BASE), url)

    def test_cross_origin_and_downgrade_redirects_refused(self):
        sessions = [
            FakeSession(gets=[FakeResponse(status_code=302, headers={"Location": "https://evil.example/x"})]),
            FakeSession(gets=[csrf()], posts=[FakeResponse(status_code=302, headers={"Location": "http://10.10.20.252/x"})]),
        ]
        for session in sessions:
            with self.assertRaises(RuntimeError):
                pfrestore.download_config_bytes(session, BASE, 10, verify="ca.pem")
        self.assertIs(sessions[0].calls[0][2]["allow_redirects"], False)

    def test_same_origin_redirects_followed_307_preserves_body(self):
        session = FakeSession(
            gets=[FakeResponse(status_code=302, headers={"Location": "/diag_backup.php?next=1"}), csrf()],
            posts=[FakeResponse(status_code=307, headers={"Location": "/diag_backup.php"}), FakeResponse(content=XML)])
        self.assertEqual(pfrestore.download_config_bytes(session, BASE, 10, verify="ca.pem"), XML)
        self.assertEqual(session.calls[1][1], BASE + "/diag_backup.php?next=1")
        posts = [c for c in session.calls if c[0] == "POST"]
        self.assertEqual(posts[0][3], posts[1][3])
        for _m, _u, kw, _d in session.calls:
            self.assertIs(kw["allow_redirects"], False)


class TestMain(unittest.TestCase):
    def run_main(self, session, environ, extra=()):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "fw1.xml"
            config.write_bytes(XML)
            env = {"PFSENSE_PASSWORD": "secret", **environ}
            with mock.patch.dict(sys.modules, {"requests": fake_requests(session)}), mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(io.StringIO()):
                return pfrestore.main([BASE, str(config), *extra])

    def test_ambiguous_env_ca_readback_verifies_every_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_ca, session = ca_file(tmp), main_session("Done")
            self.assertEqual(self.run_main(session, {"REQUESTS_CA_BUNDLE": str(env_ca)}), 0)
            self.assertEqual(session.verify, str(env_ca))
            for _m, _u, kw, _d in session.calls:
                self.assertEqual(kw["verify"], str(env_ca))
            for _m, _u, kw, _d in session.calls[-2:]:
                self.assertIs(kw["allow_redirects"], False)

    def test_no_download_cases(self):
        cases = [(REBOOT, 0), ("The configuration could not be restored (file upload error).", 1), ("Done", 1)]
        for text, expected in cases:  # reboot=success, could-not=error, ambiguous+unverified=fail
            session = main_session(text)
            self.assertEqual(self.run_main(session, {}), expected, text)
            self.assertEqual(len(session.posts), 1, text)  # download POST never consumed

    def test_ambiguous_download_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = main_session("Done", download=OTHER)
            self.assertEqual(self.run_main(session, {"REQUESTS_CA_BUNDLE": str(ca_file(tmp))}), 1)

    def test_upload_cross_origin_redirect_refused(self):
        session = FakeSession([csrf("t1"), csrf("t2")],
                              [FakeResponse("welcome"), FakeResponse(status_code=302, headers={"Location": "https://evil.example/x"})])
        self.assertEqual(self.run_main(session, {}), 1)
        self.assertEqual(len(session.calls), 4)

    def test_response_html_written_0600(self):
        session = main_session("Configuration restored successfully.")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "sub" / "resp.html"
            self.assertEqual(self.run_main(session, {}, ["--response-html", str(out)]), 0)
            self.assertEqual(out.stat().st_mode & 0o777, 0o600)
            self.assertIn("Configuration restored", out.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
