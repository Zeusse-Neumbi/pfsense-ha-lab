"""Unit tests for pfrestore.py / golden.py TLS, readback and classifier.

Covers the fourth CodeRabbit round on PR #39 with fake ``requests``
sessions (no network, no VM): explicit ``--ca-file`` wins over a
validated ``REQUESTS_CA_BUNDLE``/``CURL_CA_BUNDLE`` environment bundle,
which in turn is used instead of silently downgrading to unverified
TLS; ambiguous-restore readbacks follow only same-origin HTTPS
redirects; the restore classifier must not call "could not be
restored" a success; and a correctly prepared CA *directory* from
``REQUESTS_CA_BUNDLE``/``CURL_CA_BUNDLE`` (or ``--ca-file``) keeps
working, as Requests accepts a directory as ``verify``.

Run: python3 -m unittest discover -s tools/tests -v
"""
import contextlib
import importlib.util
import io
import os
import ssl
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load(name, relpath):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / relpath)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    # dataclasses looks the module up in sys.modules during exec.
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


pfrestore = _load("pfrestore", "infra/kvm/provision/pfrestore.py")
golden = _load("golden", "infra/kvm/golden/golden.py")

BASE = "https://10.10.20.252"
XML_BYTES = (
    b'<?xml version="1.0" encoding="UTF-8"?>\n'
    b"<pfsense><system><hostname>fw1</hostname></system></pfsense>"
)


class FakeResponse:
    def __init__(self, text="", *, content=None, status_code=200,
                 headers=None, url=""):
        self.text = text
        self.content = text.encode() if content is None else content
        self.status_code = status_code
        self.headers = headers or {}
        self.url = url

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def csrf_page(token="tok"):
    return FakeResponse(f'<input name="__csrf_magic" value="{token}">')


class FakeSession:
    """Records every get/post call and replays queued responses."""

    def __init__(self, gets=(), posts=()):
        self.verify = True
        self.get_responses = list(gets)
        self.post_responses = list(posts)
        self.calls = []  # (method, url, kwargs, data)

    def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs, None))
        response = self.get_responses.pop(0)
        response.url = url
        return response

    def post(self, url, data=None, **kwargs):
        self.calls.append(("POST", url, kwargs, data))
        response = self.post_responses.pop(0)
        response.url = url
        return response

    def calls_for(self, method):
        return [call for call in self.calls if call[0] == method]


def make_ca_file(directory, name="ca.pem"):
    path = Path(directory) / name
    path.write_text("test bundle\n", encoding="utf-8")
    return path


def make_ca_dir(directory, name="ca"):
    path = Path(directory) / name
    path.mkdir(parents=True, exist_ok=True)
    return path


class TestClassifyRestoreResponse(unittest.TestCase):
    def classify(self, text):
        return pfrestore.classify_restore_response(
            f"<html><body>{text}</body></html>", 200
        )[0]

    def test_could_not_be_restored_is_error(self):
        # Regression: pfSense 2.7.2 upload-failure wording used to
        # match the loose success patterns ("configuration ... restored").
        self.assertEqual(
            self.classify(
                "The configuration could not be restored "
                "(file upload error)."
            ),
            "error",
        )
        self.assertEqual(
            self.classify("The configuration could not be restored."),
            "error",
        )

    def test_negated_restored_is_error(self):
        self.assertEqual(
            self.classify("Configuration was not restored."), "error"
        )
        self.assertEqual(
            self.classify("The configuration was unsuccessful."), "error"
        )

    def test_reboot_notice_is_success(self):
        self.assertEqual(
            self.classify(
                "The firewall configuration has been changed. "
                "The firewall is now rebooting."
            ),
            "success",
        )

    def test_single_reboot_sentence_is_ambiguous(self):
        self.assertEqual(
            self.classify("The firewall is now rebooting."), "ambiguous"
        )

    def test_positive_confirmations_are_success(self):
        for text in (
            "Configuration restored successfully.",
            "The configuration was restored.",
            "Restore successful.",
        ):
            self.assertEqual(self.classify(text), "success", text)

    def test_no_wording_is_ambiguous(self):
        self.assertEqual(self.classify("Done"), "ambiguous")


class TestEnvCaResolution(unittest.TestCase):
    def test_pfrestore_flag_wins_over_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            flag = make_ca_file(tmp, "flag.pem")
            env_ca = make_ca_file(tmp, "env.pem")
            self.assertEqual(
                pfrestore.resolve_ca_verify(
                    flag, {"REQUESTS_CA_BUNDLE": str(env_ca)}
                ),
                str(flag),
            )

    def test_pfrestore_env_used_when_flag_omitted(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_ca = make_ca_file(tmp)
            curl_ca = make_ca_file(tmp, "curl.pem")
            self.assertEqual(
                pfrestore.resolve_ca_verify(
                    None, {"REQUESTS_CA_BUNDLE": str(env_ca)}
                ),
                str(env_ca),
            )
            # Empty REQUESTS_CA_BUNDLE falls through to CURL_CA_BUNDLE.
            self.assertEqual(
                pfrestore.resolve_ca_verify(
                    None,
                    {
                        "REQUESTS_CA_BUNDLE": "",
                        "CURL_CA_BUNDLE": str(curl_ca),
                    },
                ),
                str(curl_ca),
            )
            self.assertIs(
                pfrestore.resolve_ca_verify(None, {}), False
            )

    def test_pfrestore_invalid_env_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            valid = make_ca_file(tmp)
            with self.assertRaises(ValueError):
                pfrestore.resolve_ca_verify(
                    None,
                    {"REQUESTS_CA_BUNDLE": "/nonexistent/ca.pem"},
                )
            # First non-empty variable wins, so a valid CURL bundle
            # does not paper over an invalid REQUESTS_CA_BUNDLE.
            with self.assertRaises(ValueError):
                pfrestore.resolve_ca_verify(
                    None,
                    {
                        "REQUESTS_CA_BUNDLE": "/nonexistent/ca.pem",
                        "CURL_CA_BUNDLE": str(valid),
                    },
                )

    def test_pfrestore_env_directory_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            ca_dir = make_ca_dir(tmp)
            flag = make_ca_file(tmp, "flag.pem")
            # A directory env bundle is passed through as verify
            # (Requests/urllib3 treats it as a CA directory/capath).
            self.assertEqual(
                pfrestore.env_ca_bundle({"REQUESTS_CA_BUNDLE": str(ca_dir)}),
                str(ca_dir),
            )
            self.assertEqual(
                pfrestore.resolve_ca_verify(
                    None, {"CURL_CA_BUNDLE": str(ca_dir)}
                ),
                str(ca_dir),
            )
            # Explicit --ca-file (file or directory) still wins.
            self.assertEqual(
                pfrestore.resolve_ca_verify(
                    flag, {"REQUESTS_CA_BUNDLE": str(ca_dir)}
                ),
                str(flag),
            )
            self.assertEqual(
                pfrestore.resolve_ca_verify(
                    ca_dir, {"REQUESTS_CA_BUNDLE": str(flag)}
                ),
                str(ca_dir),
            )
            # Nonexistent paths remain rejected.
            with self.assertRaises(ValueError):
                pfrestore.resolve_ca_verify(
                    None, {"REQUESTS_CA_BUNDLE": str(Path(tmp) / "nope")}
                )

    def test_golden_env_directory_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            ca_dir = make_ca_dir(tmp)
            flag = make_ca_file(tmp, "flag.pem")
            self.assertEqual(
                golden.env_ca_bundle({"REQUESTS_CA_BUNDLE": str(ca_dir)}),
                str(ca_dir),
            )
            self.assertEqual(
                golden.resolve_ca_verify(
                    None, {"CURL_CA_BUNDLE": str(ca_dir)}
                ),
                str(ca_dir),
            )
            self.assertEqual(
                golden.resolve_ca_verify(
                    flag, {"REQUESTS_CA_BUNDLE": str(ca_dir)}
                ),
                str(flag),
            )
            self.assertEqual(
                golden.resolve_ca_verify(
                    ca_dir, {"REQUESTS_CA_BUNDLE": str(flag)}
                ),
                str(ca_dir),
            )
            with self.assertRaises(golden.GoldenError):
                golden.env_ca_bundle(
                    {"REQUESTS_CA_BUNDLE": str(Path(tmp) / "nope")}
                )
            # The stdlib GUI-check context loads a directory as
            # capath (not cafile) and stays verified, whether the
            # directory comes from --ca-file or the environment.
            context = golden.ssl_context_for(ca_dir)
            self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
            self.assertTrue(context.check_hostname)
            with mock.patch.dict(
                os.environ, {"REQUESTS_CA_BUNDLE": str(ca_dir)}, clear=True
            ):
                env_context = golden.ssl_context_for(None)
            self.assertEqual(env_context.verify_mode, ssl.CERT_REQUIRED)
            self.assertTrue(env_context.check_hostname)

    def test_golden_flag_wins_and_env_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            flag = make_ca_file(tmp, "flag.pem")
            env_ca = make_ca_file(tmp, "env.pem")
            self.assertEqual(
                golden.resolve_ca_verify(
                    flag, {"REQUESTS_CA_BUNDLE": str(env_ca)}
                ),
                str(flag),
            )
            self.assertEqual(
                golden.resolve_ca_verify(
                    None, {"CURL_CA_BUNDLE": str(env_ca)}
                ),
                str(env_ca),
            )
            self.assertIs(golden.resolve_ca_verify(None, {}), False)
            with self.assertRaises(golden.GoldenError):
                golden.resolve_ca_verify(
                    None, {"CURL_CA_BUNDLE": "/nonexistent/ca.pem"}
                )


class TestSameOriginHttps(unittest.TestCase):
    def test_same_origin_variants(self):
        for url in (
            "https://10.10.20.252/diag_backup.php",
            "https://10.10.20.252:443/diag_backup.php",
            "https://FW1.EXAMPLE/diag_backup.php",
        ):
            base = "https://10.10.20.252"
            if "EXAMPLE" in url:
                base = "https://fw1.example"
            self.assertTrue(pfrestore._same_origin_https(url, base), url)

    def test_cross_origin_and_downgrade_refused(self):
        for url in (
            "https://evil.example/diag_backup.php",
            "https://10.10.20.253/diag_backup.php",
            "http://10.10.20.252/diag_backup.php",
            "https://10.10.20.252:8443/diag_backup.php",
            "https://user@10.10.20.252/diag_backup.php",
        ):
            self.assertFalse(
                pfrestore._same_origin_https(url, BASE), url
            )


class TestReadbackRedirects(unittest.TestCase):
    def download(self, session):
        return pfrestore.download_config_bytes(
            session, BASE, 10, verify="ca.pem"
        )

    def test_cross_origin_get_redirect_refused(self):
        session = FakeSession(
            gets=[
                FakeResponse(
                    "",
                    status_code=302,
                    headers={
                        "Location": "https://evil.example/diag_backup.php"
                    },
                )
            ]
        )
        with self.assertRaises(RuntimeError):
            self.download(session)
        self.assertEqual(session.calls_for("POST"), [])
        self.assertIs(
            session.calls[0][2]["allow_redirects"], False
        )

    def test_http_downgrade_post_redirect_refused(self):
        session = FakeSession(
            gets=[csrf_page()],
            posts=[
                FakeResponse(
                    "",
                    status_code=302,
                    headers={
                        "Location": "http://10.10.20.252/diag_backup.php"
                    },
                )
            ],
        )
        with self.assertRaises(RuntimeError):
            self.download(session)
        self.assertEqual(len(session.calls_for("POST")), 1)

    def test_cross_origin_post_redirect_refused(self):
        session = FakeSession(
            gets=[csrf_page()],
            posts=[
                FakeResponse(
                    "",
                    status_code=307,
                    headers={
                        "Location": "https://10.10.20.253/diag_backup.php"
                    },
                )
            ],
        )
        with self.assertRaises(RuntimeError):
            self.download(session)
        self.assertEqual(len(session.calls_for("POST")), 1)

    def test_same_origin_get_redirect_followed(self):
        session = FakeSession(
            gets=[
                FakeResponse(
                    "",
                    status_code=302,
                    headers={"Location": "/diag_backup.php?next=1"},
                ),
                csrf_page(),
            ],
            posts=[FakeResponse(content=XML_BYTES)],
        )
        self.assertEqual(self.download(session), XML_BYTES)
        self.assertEqual(
            session.calls_for("GET")[1][1],
            "https://10.10.20.252/diag_backup.php?next=1",
        )

    def test_same_origin_post_307_preserves_body(self):
        session = FakeSession(
            gets=[csrf_page()],
            posts=[
                FakeResponse(
                    "",
                    status_code=307,
                    headers={"Location": "/diag_backup.php"},
                ),
                FakeResponse(content=XML_BYTES),
            ],
        )
        self.assertEqual(self.download(session), XML_BYTES)
        posts = session.calls_for("POST")
        self.assertEqual(len(posts), 2)
        self.assertEqual(posts[0][3], posts[1][3])
        for _method, _url, kwargs, _data in session.calls:
            self.assertIs(kwargs["allow_redirects"], False)


def fake_requests_module(session):
    module = types.ModuleType("requests")

    class RequestException(Exception):
        pass

    module.RequestException = RequestException
    module.Session = lambda: session
    return module


class TestGoldenFetchConfigTls(unittest.TestCase):
    def setUp(self):
        golden._TLS_WARNING_ISSUED = False

    def fetch(self, session, environ, ca_file=None):
        with mock.patch.dict(sys.modules, {"requests": fake_requests_module(session)}):
            with mock.patch.dict(os.environ, environ, clear=True):
                return golden.fetch_config(
                    golden.NODES[0], "admin", "secret", ca_file=ca_file
                )

    def scripted_session(self):
        return FakeSession(
            gets=[csrf_page("tok1"), csrf_page("tok2")],
            posts=[
                FakeResponse("welcome"),
                FakeResponse(content=b"<pfsense/>"),
            ],
        )

    def assert_all_verify(self, session, expected):
        self.assertEqual(session.verify, expected)
        self.assertTrue(session.calls)
        for _method, _url, kwargs, _data in session.calls:
            self.assertEqual(kwargs["verify"], expected)

    def test_env_bundle_used_on_every_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_ca = make_ca_file(tmp)
            session = self.scripted_session()
            content = self.fetch(
                session, {"REQUESTS_CA_BUNDLE": str(env_ca)}
            )
            self.assertEqual(content, b"<pfsense/>")
            self.assert_all_verify(session, str(env_ca))

    def test_flag_wins_over_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            flag = make_ca_file(tmp, "flag.pem")
            env_ca = make_ca_file(tmp, "env.pem")
            session = self.scripted_session()
            self.fetch(
                session,
                {"REQUESTS_CA_BUNDLE": str(env_ca)},
                ca_file=flag,
            )
            self.assert_all_verify(session, str(flag))

    def test_env_directory_used_on_every_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            ca_dir = make_ca_dir(tmp)
            flag = make_ca_file(tmp, "flag.pem")
            session = self.scripted_session()
            self.fetch(session, {"REQUESTS_CA_BUNDLE": str(ca_dir)})
            self.assert_all_verify(session, str(ca_dir))
            # An explicit --ca-file directory wins over an env file.
            session = self.scripted_session()
            self.fetch(
                session,
                {"REQUESTS_CA_BUNDLE": str(flag)},
                ca_file=ca_dir,
            )
            self.assert_all_verify(session, str(ca_dir))

    def test_neither_flag_nor_env_is_unverified(self):
        session = self.scripted_session()
        self.fetch(session, {})
        self.assert_all_verify(session, False)

    def test_invalid_env_rejected_before_any_request(self):
        session = self.scripted_session()
        with self.assertRaises(golden.GoldenError):
            self.fetch(
                session, {"REQUESTS_CA_BUNDLE": "/nonexistent/ca.pem"}
            )
        self.assertEqual(session.calls, [])


class TestPfrestoreMainEnvCa(unittest.TestCase):
    def test_env_bundle_enables_readback_and_verifies_every_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_ca = make_ca_file(tmp)
            config = Path(tmp) / "fw1-base.xml"
            config.write_bytes(XML_BYTES)
            session = FakeSession(
                gets=[csrf_page("t1"), csrf_page("t2"), csrf_page("t3")],
                posts=[
                    FakeResponse("welcome"),
                    FakeResponse("Done"),  # ambiguous restore response
                    FakeResponse(content=XML_BYTES),
                ],
            )
            module = fake_requests_module(session)
            with mock.patch.dict(sys.modules, {"requests": module}):
                with mock.patch.dict(
                    os.environ,
                    {
                        "PFSENSE_PASSWORD": "secret",
                        "REQUESTS_CA_BUNDLE": str(env_ca),
                    },
                    clear=True,
                ):
                    with contextlib.redirect_stdout(io.StringIO()):
                        result = pfrestore.main([BASE, str(config)])
            self.assertEqual(result, 0)
            self.assertEqual(session.verify, str(env_ca))
            for _method, _url, kwargs, _data in session.calls:
                self.assertEqual(kwargs["verify"], str(env_ca))
            readback_calls = session.calls[-2:]
            for _method, _url, kwargs, _data in readback_calls:
                self.assertIs(kwargs["allow_redirects"], False)

    def test_ca_directory_flag_and_env_directory_verify_every_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            ca_dir = make_ca_dir(tmp)
            config = Path(tmp) / "fw1-base.xml"
            config.write_bytes(XML_BYTES)
            session = FakeSession(
                gets=[csrf_page("t1"), csrf_page("t2"), csrf_page("t3")],
                posts=[
                    FakeResponse("welcome"),
                    FakeResponse("Done"),  # ambiguous restore response
                    FakeResponse(content=XML_BYTES),
                ],
            )
            module = fake_requests_module(session)
            with mock.patch.dict(sys.modules, {"requests": module}):
                with mock.patch.dict(
                    os.environ,
                    {
                        "PFSENSE_PASSWORD": "secret",
                        "REQUESTS_CA_BUNDLE": str(ca_dir),
                    },
                    clear=True,
                ):
                    with contextlib.redirect_stdout(io.StringIO()):
                        result = pfrestore.main(
                            [BASE, str(config), "--ca-file", str(ca_dir)]
                        )
            self.assertEqual(result, 0)
            self.assertEqual(session.verify, str(ca_dir))
            for _method, _url, kwargs, _data in session.calls:
                self.assertEqual(kwargs["verify"], str(ca_dir))


class TestDocsRegression(unittest.TestCase):
    def read(self, relpath):
        text = (REPO_ROOT / relpath).read_text(encoding="utf-8")
        return " ".join(text.split())

    def test_coderabbit_docs_pin_risk_and_trusted_pr_toggle(self):
        for relpath in (
            "docs/en/07-coderabbit.md",
            "docs/fr/07-coderabbit.md",
        ):
            text = self.read(relpath)
            self.assertIn(
                "reviews.auto_approvals.max_merge_risk: low", text, relpath
            )
            self.assertIn(
                "Allow configuration changes from trusted PRs",
                text,
                relpath,
            )
            self.assertIn("submitted_at", text, relpath)

    def test_coderabbit_docs_require_post_request_approval(self):
        en = self.read("docs/en/07-coderabbit.md")
        self.assertIn("submitted after the request", en)
        self.assertIn("predates the review request", en)
        fr = self.read("docs/fr/07-coderabbit.md")
        self.assertIn("soumise après la demande", fr)
        self.assertIn(
            "Une approbation antérieure à la demande de revue", fr
        )

    def test_tls_readmes_document_env_bundle(self):
        for relpath in (
            "infra/kvm/provision/README.en.md",
            "infra/kvm/provision/README.fr.md",
            "infra/kvm/golden/README.en.md",
            "infra/kvm/golden/README.fr.md",
        ):
            text = self.read(relpath)
            self.assertIn("REQUESTS_CA_BUNDLE", text, relpath)
            self.assertIn("CURL_CA_BUNDLE", text, relpath)
            # CA directories from the environment keep working.
            if relpath.endswith(".en.md"):
                self.assertIn("directory", text, relpath)
            else:
                self.assertIn("répertoire", text, relpath)

    def test_coderabbit_docs_pin_auto_pause_disabled(self):
        for relpath in (
            "docs/en/07-coderabbit.md",
            "docs/fr/07-coderabbit.md",
        ):
            text = self.read(relpath)
            self.assertIn(
                "reviews.auto_review.auto_pause_after_reviewed_commits` | `0`",
                text,
                relpath,
            )
            self.assertIn(
                "auto_pause_after_reviewed_commits: 0", text, relpath
            )


if __name__ == "__main__":
    unittest.main()
