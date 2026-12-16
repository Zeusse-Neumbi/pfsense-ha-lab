"""Offline tests for golden.py hardening (#53): per-request CA verify,
known_hosts TOFU policy, threaded SSH reads, atomic 0600 writes.
Run: python3 -m unittest discover -s tools/tests -v"""
import contextlib
import importlib.util
import io
import os
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]

def _load(name, relpath):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / relpath)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[name] = module  # dataclasses needs this during exec
    spec.loader.exec_module(module)
    return module

golden = _load("golden", "infra/kvm/golden/golden.py")
SSH_OUT = b"fw1\n---IFCONFIG---\nvtnet0: x\n\tinet 10.10.10.11 netmask 0xffffff00\nvtnet1: x\n\tinet 10.10.20.252 netmask 0xffffff00\nvtnet2: x\n\tinet 172.16.20.1 netmask 0xfffffffc\n"

def csrf_page(tok="tok"):
    return f'<input type="hidden" name="__csrf_magic" value="{tok}">'

class FakeResponse:
    def __init__(self, text="", *, content=None, status_code=200):
        self.text, self.status_code = text, status_code
        self.content = text.encode() if content is None else content
    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

def make_session():
    session = mock.MagicMock()
    session.get.side_effect = [FakeResponse(csrf_page("t1")), FakeResponse(csrf_page("t2"))]
    session.post.side_effect = [FakeResponse("ok"), FakeResponse(content=b"<pfsense/>")]
    return session

class TestCaResolution(unittest.TestCase):
    def test_precedence_contexts_and_invalid_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            flag, env_ca, ca_dir = Path(tmp) / "f.pem", Path(tmp) / "e.pem", Path(tmp) / "d"
            [p.touch() for p in (flag, env_ca)]
            ca_dir.mkdir()
            r = golden.resolve_ca_verify
            self.assertEqual(r(flag, {"REQUESTS_CA_BUNDLE": str(env_ca)}), str(flag))
            self.assertEqual(r(None, {"CURL_CA_BUNDLE": str(env_ca)}), str(env_ca))
            self.assertEqual(r(None, {"REQUESTS_CA_BUNDLE": str(ca_dir)}), str(ca_dir))
            self.assertEqual(r(None, {"REQUESTS_CA_BUNDLE": "", "CURL_CA_BUNDLE": str(env_ca)}), str(env_ca))
            self.assertIs(r(None, {}), False)
            with self.assertRaises(golden.GoldenError):
                r(None, {"REQUESTS_CA_BUNDLE": str(Path(tmp) / "nope")})
            ctx = golden.ssl_context_for(ca_dir)  # directory = capath, verified
            self.assertEqual(ctx.verify_mode, golden.ssl.CERT_REQUIRED)
            self.assertTrue(ctx.check_hostname)
            empty = Path(tmp) / "empty.pem"
            empty.touch()
            with self.assertRaises(golden.GoldenError):  # bad cafile wrapped
                golden.ssl_context_for(empty)
            golden._TLS_WARNING_ISSUED = False
            err = io.StringIO()
            with mock.patch.dict(os.environ, {}, clear=True), contextlib.redirect_stderr(err):
                unverified = golden.ssl_context_for(None)
                golden.ssl_context_for(None)  # warning only once
            self.assertEqual(unverified.verify_mode, golden.ssl.CERT_NONE)
            self.assertFalse(unverified.check_hostname)
            self.assertEqual(err.getvalue().count("WARNING"), 1)

class TestFetchConfigTls(unittest.TestCase):
    def setUp(self):
        golden._TLS_WARNING_ISSUED = True  # keep test output clean
    def fetch(self, session, environ, ca_file=None):
        module = types.ModuleType("requests")
        module.Session = lambda: session
        with mock.patch.dict(sys.modules, {"requests": module}):
            with mock.patch.dict(os.environ, environ, clear=True):
                return golden.fetch_config(golden.NODES[0], "admin", "secret", ca_file=ca_file)
    def assert_all_verify(self, session, expected):
        self.assertEqual(session.verify, expected)
        calls = session.get.call_args_list + session.post.call_args_list
        self.assertEqual(len(calls), 4)
        for call in calls:
            self.assertEqual(call.kwargs["verify"], expected)
    def test_per_request_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_ca, flag = Path(tmp) / "e.pem", Path(tmp) / "f.pem"
            [p.touch() for p in (env_ca, flag)]
            s = make_session()
            self.assertEqual(self.fetch(s, {"REQUESTS_CA_BUNDLE": str(env_ca)}), b"<pfsense/>")
            self.assert_all_verify(s, str(env_ca))
            s = make_session()
            self.fetch(s, {"REQUESTS_CA_BUNDLE": str(env_ca)}, ca_file=flag)
            self.assert_all_verify(s, str(flag))  # flag wins over env
            s = make_session()
            self.fetch(s, {})
            self.assert_all_verify(s, False)
            s = make_session()
            with self.assertRaises(golden.GoldenError):  # invalid env: no request at all
                self.fetch(s, {"REQUESTS_CA_BUNDLE": "/nonexistent/ca.pem"})
            self.assertEqual(s.get.call_args_list + s.post.call_args_list, [])

class FakeChannel:
    def __init__(self):
        self.closed = False
        self.event = threading.Event()
    def close(self):
        self.closed = True
        self.event.set()

class FakeStream:
    def __init__(self, data=b"", *, exc=None, channel=None, wait_event=None):
        self.data, self.exc, self.channel, self.wait_event = data, exc, channel, wait_event
    def read(self):
        if self.wait_event is not None:
            self.wait_event.wait(5)
        if self.exc is not None:
            raise self.exc
        return self.data

class TestReadChannels(unittest.TestCase):
    def test_concurrent_drain(self):
        self.assertEqual(golden.read_channels(FakeStream(b"out"), FakeStream(b"err")), (b"out", b"err"))
    def test_reader_error_closes_channel_and_reraises(self):
        ch = FakeChannel()
        stdout = FakeStream(exc=RuntimeError("boom"), channel=ch)
        stderr = FakeStream(b"err", channel=ch, wait_event=ch.event)  # unblocks on close
        with self.assertRaises(RuntimeError):
            golden.read_channels(stdout, stderr)
        self.assertTrue(ch.closed)
    def test_keyboard_interrupt_closes_channel_and_reraises(self):
        ch = FakeChannel()
        stdout = FakeStream(b"out", channel=ch, wait_event=ch.event)
        stderr = FakeStream(b"err", channel=ch)
        class FlakyThread(threading.Thread):
            def join(self, timeout=None):
                if not getattr(self, "_ki_raised", False):
                    self._ki_raised = True
                    raise KeyboardInterrupt
                return super().join(timeout)
        with mock.patch.object(threading, "Thread", FlakyThread):
            with self.assertRaises(KeyboardInterrupt):
                golden.read_channels(stdout, stderr)
        self.assertTrue(ch.closed)

class TestHostKeyPolicy(unittest.TestCase):
    def run_ssh(self, tmp, auto):
        RejectPolicy = type("RejectPolicy", (), {})
        AutoAddPolicy = type("AutoAddPolicy", (), {})
        client = mock.MagicMock()
        client.exec_command.return_value = (None, FakeStream(SSH_OUT), FakeStream(b""))
        module = types.ModuleType("paramiko")
        module.SSHClient = lambda: client
        module.RejectPolicy, module.AutoAddPolicy = RejectPolicy, AutoAddPolicy
        with mock.patch.dict(sys.modules, {"paramiko": module}):
            with mock.patch.dict(os.environ, {"HOME": tmp}):  # expanduser("~/.ssh/...")
                ok, _ = golden.ssh_check(golden.NODES[0], "admin", "secret", auto_add_host_key=auto)
        return ok, client.set_missing_host_key_policy.call_args.args[0]
    def test_default_reject_vs_explicit_tofu(self):
        with tempfile.TemporaryDirectory() as tmp:
            ok, policy = self.run_ssh(tmp, auto=False)
            self.assertTrue(ok)
            self.assertEqual(type(policy).__name__, "RejectPolicy")
            self.assertFalse((Path(tmp) / ".ssh" / "known_hosts").exists())
        with tempfile.TemporaryDirectory() as tmp:
            ok, policy = self.run_ssh(tmp, auto=True)
            self.assertTrue(ok)
            self.assertEqual(type(policy).__name__, "AutoAddPolicy")
            known_hosts = Path(tmp) / ".ssh" / "known_hosts"
            self.assertEqual(known_hosts.stat().st_mode & 0o777, 0o600)
            self.assertEqual(known_hosts.parent.stat().st_mode & 0o777, 0o700)

class TestPrivateWrites(unittest.TestCase):
    def test_write_private_atomic_0600_and_tofu_preserves_existing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sub" / "f-config.xml"
            golden.write_private(path, b"<pfsense/>")
            self.assertEqual(path.read_bytes(), b"<pfsense/>")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            path.chmod(0o644)
            golden.write_private(path, b"new")  # overwrite: never wider mid-write
            self.assertEqual(path.read_bytes(), b"new")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual([p.name for p in path.parent.iterdir()], ["f-config.xml"])
            known_hosts = Path(tmp) / ".ssh" / "known_hosts"
            known_hosts.parent.mkdir()
            known_hosts.write_text("key\n")
            known_hosts.chmod(0o644)
            golden.prepare_tofu_known_hosts(known_hosts)  # existing file untouched
            self.assertEqual(known_hosts.read_text(), "key\n")
            self.assertEqual(known_hosts.stat().st_mode & 0o777, 0o644)

class TestParser(unittest.TestCase):
    def test_verify_flags_and_missing_ca_file(self):
        args = golden.build_parser().parse_args(["verify", "--ca-file", "/tmp/ca.pem", "--auto-add-host-key"])
        self.assertEqual(args.ca_file, Path("/tmp/ca.pem"))
        self.assertTrue(args.auto_add_host_key)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(golden.main(["verify", "--ca-file", "/nonexistent/ca.pem"]), 1)
