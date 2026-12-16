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
            golden._TLS_WARNING_ISSUED = False
            err = io.StringIO()
            with mock.patch.dict(os.environ, {}, clear=True), contextlib.redirect_stderr(err):
                unverified = golden.ssl_context_for(None)
                golden.ssl_context_for(None)  # warning only once
            self.assertEqual(unverified.verify_mode, golden.ssl.CERT_NONE)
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
        self.assertTrue(all(call.kwargs["verify"] == expected for call in calls))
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
                if getattr(self, "_ki_raised", False):
                    return super().join(timeout)
                self._ki_raised = True
                raise KeyboardInterrupt
        with mock.patch.object(threading, "Thread", FlakyThread):
            with self.assertRaises(KeyboardInterrupt):
                golden.read_channels(stdout, stderr)
        self.assertTrue(ch.closed)

class TestHostKeyPolicy(unittest.TestCase):
    def run_ssh(self, tmp, auto):
        client = mock.MagicMock()
        client.exec_command.return_value = (None, FakeStream(SSH_OUT), FakeStream(b""))
        loaded = []
        def spy(path):  # like Paramiko 3.5: @marker lines raise InvalidHostKey
            lines = Path(path).read_text().splitlines()
            if any(line.startswith("@") for line in lines):
                raise RuntimeError("InvalidHostKey")
            loaded.extend(lines)
        client.load_system_host_keys.side_effect = spy
        client.load_host_keys.side_effect = spy
        module = types.ModuleType("paramiko")
        module.SSHClient = lambda: client
        module.RejectPolicy = type("RejectPolicy", (), {})
        with mock.patch.dict(sys.modules, {"paramiko": module}):
            with mock.patch.dict(os.environ, {"HOME": tmp}):  # expanduser("~/.ssh/...")
                ok, _ = golden.ssh_check(golden.NODES[0], "admin", "secret", auto_add_host_key=auto)
        return ok, client.set_missing_host_key_policy.call_args.args[0], loaded
    def test_default_reject_vs_explicit_tofu(self):
        with tempfile.TemporaryDirectory() as tmp:
            ok, policy, _ = self.run_ssh(tmp, auto=False)
            self.assertTrue(ok)
            self.assertEqual(type(policy).__name__, "RejectPolicy")
            self.assertFalse((Path(tmp) / ".ssh" / "known_hosts").exists())
        with tempfile.TemporaryDirectory() as tmp:
            ok, policy, _ = self.run_ssh(tmp, auto=True)
            self.assertTrue(ok)
            self.assertEqual(type(policy).__name__, "TofuHostKeyPolicy")
            # mock connect never invokes the policy: no implicit file creation
            self.assertFalse((Path(tmp) / ".ssh" / "known_hosts").exists())
    def test_cert_authority_marker_tolerated(self):
        key = "AAAAC3NzaC1lZDI1NTE5AAAAIFENxjrkz8iAMd7HD33rJDLu9aZps16VyD84oCAM4J4Y"
        with tempfile.TemporaryDirectory() as tmp:
            ssh_dir = Path(tmp) / ".ssh"
            ssh_dir.mkdir()
            (ssh_dir / "known_hosts").write_text(
                f"@cert-authority *.example,*.corp ssh-ed25519 {key}\n"
                f"10.10.20.252 ssh-ed25519 {key}\n")
            ok, policy, loaded = self.run_ssh(tmp, auto=False)
            self.assertTrue(ok)
            self.assertEqual(type(policy).__name__, "RejectPolicy")
            self.assertIn(f"10.10.20.252 ssh-ed25519 {key}", loaded)
            args = golden.build_parser().parse_args(["verify", "--ca-file", "/tmp/ca.pem", "--auto-add-host-key"])
            self.assertEqual(args.ca_file, Path("/tmp/ca.pem"))
            self.assertTrue(args.auto_add_host_key)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(golden.main(["verify", "--ca-file", "/nonexistent/ca.pem"]), 1)

class TestPrivateWrites(unittest.TestCase):
    def test_write_private_and_tofu_append_atomic_0600(self):
        class FakeKey:
            def get_name(self): return "ssh-ed25519"
            def get_base64(self): return "AAAAFAKE"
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
            golden.append_known_host_key(known_hosts, "10.10.20.252", FakeKey())
            entry = "10.10.20.252 ssh-ed25519 AAAAFAKE\n"
            self.assertEqual(known_hosts.read_text(), entry)
            self.assertEqual(known_hosts.stat().st_mode & 0o777, 0o600)
            self.assertEqual(known_hosts.parent.stat().st_mode & 0o777, 0o700)
            golden.append_known_host_key(known_hosts, "10.10.20.252", FakeKey())  # duplicate: no-op
            self.assertEqual(known_hosts.read_text(), entry)
            known_hosts.write_text("previous\n")  # changed meanwhile: re-read, never clobber
            golden.append_known_host_key(known_hosts, "10.10.20.253", FakeKey())
            expected = "previous\n" + entry.replace("252", "253")
            self.assertEqual(known_hosts.read_text(), expected)
            self.assertEqual([p.name for p in known_hosts.parent.iterdir()], ["known_hosts"])
            with mock.patch.object(golden.os, "replace", side_effect=OSError("boom")):
                with self.assertRaises(OSError):
                    golden.append_known_host_key(known_hosts, "10.10.20.254", FakeKey())
            self.assertEqual(known_hosts.read_text(), expected)  # failed write: unchanged
