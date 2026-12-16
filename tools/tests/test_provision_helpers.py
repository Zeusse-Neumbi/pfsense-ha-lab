"""Offline tests for M1 provision helpers (fakes/mocks/temp dirs, no network/VM)."""
import contextlib
import importlib.util
import io
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[2]
PROV = ROOT / "infra/kvm/provision"
sys.path.insert(0, str(PROV))
def load(name):
    spec = importlib.util.spec_from_file_location(name, PROV / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module
pfssh, install_fw, pfdownload, pfexport, make_base = (load(n) for n in ("pfssh", "install_fw", "pfdownload", "pfexport", "make_base_config"))
class FakeChild:
    def sendline(self, _line):
        pass
    def close(self, force=False):
        pass
    def __init__(self, script):
        self.script, self.before, self.after, self.logfile = list(script), "", "", None
    def expect(self, pattern, timeout=None):
        if pattern == "Console type":
            return 0
        index, self.before, self.after = self.script.pop(0)
        return index
class Tests(unittest.TestCase):
    def test_tofu_and_threaded_drain(self):
        parser = pfssh.build_parser()
        self.assertFalse(parser.parse_args(["h", "id"]).auto_add_host_key)
        self.assertTrue(parser.parse_args(["--auto-add-host-key", "h", "id"]).auto_add_host_key)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".ssh" / "known_hosts"
            pfssh.prepare_tofu_known_hosts(path)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
            path.write_text("preset\n", encoding="utf-8")
            pfssh.prepare_tofu_known_hosts(path)
            self.assertEqual(path.read_text(encoding="utf-8"), "preset\n")
        started = threading.Event()
        out_s = types.SimpleNamespace(read=lambda: (started.wait(2), b"out")[1])
        err_s = types.SimpleNamespace(read=lambda: (started.set(), b"err")[1])
        self.assertEqual(pfssh.read_channels(out_s, err_s), (b"out", b"err"))
    def test_ctrl_c_closes_channel(self):
        event, chan, orig_join, calls = threading.Event(), None, threading.Thread.join, {"n": 0}
        chan = types.SimpleNamespace(close=lambda: event.set())
        def flaky(self, timeout=None):
            calls["n"] += 1
            if calls["n"] == 1:
                raise KeyboardInterrupt
            return orig_join(self, timeout)
        def stream():
            return types.SimpleNamespace(read=lambda: (event.wait(2), b"")[1])
        with mock.patch.object(threading.Thread, "join", flaky), self.assertRaises(KeyboardInterrupt):
            pfssh.read_channels(stream(), stream(), channel=chan)
        self.assertTrue(event.is_set())
    def test_install_predicate_regexes(self):
        base = dict(prompt_seen=True, initial_allocation=0, max_allocation=200, allocation_threshold=100, reboot_seen=False, progress_after_threshold=False, eof_after_threshold=False)
        def pred(**kw):
            return install_fw.install_succeeded(**{**base, **kw})
        for kw in (dict(reboot_seen=True), dict(progress_after_threshold=True), dict(eof_after_threshold=True)):
            self.assertTrue(pred(**kw), kw)
        for kw in (dict(prompt_seen=False, reboot_seen=True), dict(reboot_seen=True, capture_error=True), dict(), dict(max_allocation=100, reboot_seen=True)):
            self.assertFalse(pred(**kw), kw)
        self.assertTrue(install_fw.REBOOT_RE.search("Rebooting now"))
        self.assertTrue(install_fw.PROGRESS_RE.search("Welcome to pfSense"))
    def test_force_refuses_paused_domain(self):
        args = types.SimpleNamespace(node="fw1", uri="qemu:///system", use_sg=False, force=True, reuse_domain=False)
        calls = []
        with mock.patch.object(install_fw, "domain_state", lambda *a: "paused"), mock.patch.object(install_fw, "run_virsh", lambda *a: calls.append(a) or subprocess.CompletedProcess([], 0, "", "")), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(install_fw.prepare_domain(args), 1)
        self.assertEqual(calls, [])
    def run_capture(self, script, tmp, threshold=100):
        child = FakeChild(script)
        fake = types.SimpleNamespace(TIMEOUT=0, EOF=1, spawn=lambda *a, **k: child)
        args = types.SimpleNamespace(node="fw1", uri="qemu:///system", use_sg=False, log_file=Path(tmp) / "log.txt", console_prompt_timeout=1, install_timeout=5, poll_interval=1, disk_device="vda", allocation_threshold=threshold)
        done = subprocess.CompletedProcess([], 0, "Allocation: 200\n", "")
        with mock.patch.dict(sys.modules, {"pexpect": fake}), mock.patch.object(install_fw, "run_virsh", lambda *a, **k: done), contextlib.redirect_stdout(io.StringIO()):
            return install_fw.capture_install(args)
    def test_capture_eof_and_reboot_gating(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.run_capture([(0, "", ""), (2, "", "Rebooting"), (1, "", "")], tmp), 0)
            self.assertEqual((Path(tmp) / "log.txt").stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.run_capture([(1, "", "")], tmp), 1)
            self.assertEqual(self.run_capture([(2, "", "Rebooting"), (1, "", "")], tmp, threshold=300), 1)
    def test_poll_cadence_independent_of_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            child = FakeChild([(2, "", "Rebooting"), (2, "", "Rebooting"), (1, "", "")])
            args = types.SimpleNamespace(node="fw1", uri="u", use_sg=False, log_file=Path(tmp) / "log.txt", console_prompt_timeout=1, install_timeout=5, poll_interval=60, disk_device="vda", allocation_threshold=100)
            polls, done = [], subprocess.CompletedProcess([], 0, "Allocation: 200\n", "")
            fake = types.SimpleNamespace(TIMEOUT=0, EOF=1, spawn=lambda *a, **k: child)
            with mock.patch.dict(sys.modules, {"pexpect": fake}), mock.patch.object(install_fw, "run_virsh", lambda *a: polls.append(a) or done), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(install_fw.capture_install(args), 0)
            self.assertEqual(len(polls), 1)
    def run_stage(self, *args):
        return subprocess.run(["bash", str(PROV / "stage-images.sh"), *args], capture_output=True, text=True, check=False)
    def test_stage_check_mode_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, img = Path(tmp) / "src", Path(tmp) / "img"
            src.mkdir()
            img.mkdir()
            sentinel = img / "pfSense-CE-2.7.2-unattended.iso"
            sentinel.write_bytes(b"old")
            result = self.run_stage(f"--src-dir={src}/", f"--img-dir={img}")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(sentinel.read_bytes(), b"old")
            self.assertEqual(list(img.glob("*.tmp.*")), [])
            for bad in (["--src-dir"], ["--src-dir="], ["--img-dir=--apply"]):
                self.assertEqual(self.run_stage(*bad).returncode, 2, bad)
            self.assertEqual(self.run_stage("--apply", f"--src-dir={src}", f"--img-dir={img}").returncode, 1)
    def test_ca_precedence_and_per_request_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            ca, other = Path(tmp) / "ca.pem", Path(tmp) / "env.pem"
            ca.write_text("x\n", encoding="utf-8")
            other.write_text("y\n", encoding="utf-8")
            ca_dir = Path(tmp) / "ca-dir"
            ca_dir.mkdir()
            for module in (pfdownload, pfexport):
                resolve = module.resolve_ca_verify
                self.assertEqual(resolve(ca, {"REQUESTS_CA_BUNDLE": "/nonexistent"}), str(ca))
                self.assertEqual(resolve(ca_dir, {}), str(ca_dir))
                self.assertEqual(resolve(None, {"REQUESTS_CA_BUNDLE": str(other)}), str(other))
                self.assertEqual(resolve(None, {"REQUESTS_CA_BUNDLE": "", "CURL_CA_BUNDLE": str(other)}), str(other))
                self.assertIs(resolve(None, {}), False)
                with self.assertRaises(ValueError):
                    resolve(None, {"REQUESTS_CA_BUNDLE": "/nonexistent"})
        def resp(text):
            return types.SimpleNamespace(text=text, raise_for_status=lambda: None)
        calls = []
        session = types.SimpleNamespace(get=lambda url, **kw: (calls.append(kw), resp('<input name="__csrf_magic" value="tok">'))[1], post=lambda url, data=None, **kw: (calls.append(kw), resp("ok"))[1])
        pfdownload.login(session, "https://h", "admin", "pw", 5, verify="ca.pem")
        self.assertEqual(pfdownload.backup_csrf(session, "https://h", 5, verify="ca.pem"), "tok")
        self.assertTrue(all(call.get("verify") == "ca.pem" for call in calls))
    def test_normalized_private_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            pfexport.save_html(Path(tmp) / "missing" / ".." / "h" / "x.html", "hi")
            written = Path(tmp) / "h" / "x.html"
            self.assertEqual(written.read_text(encoding="utf-8"), "hi")
            self.assertEqual(written.stat().st_mode & 0o777, 0o600)
            tree = make_base.ET.ElementTree(make_base.ET.fromstring("<pfsense/>"))
            make_base.write_config(tree, Path(tmp) / "missing2" / ".." / "cfg" / "fw1-base.xml")
            written_cfg = Path(tmp) / "cfg" / "fw1-base.xml"
            self.assertEqual(written_cfg.stat().st_mode & 0o777, 0o600)
            self.assertTrue(written_cfg.read_bytes().startswith(b"<?xml"))
    def test_export_keeps_dumps_on_auth_failure(self):
        def resp(text, url="u"):
            return types.SimpleNamespace(text=text, url=url, status_code=200, raise_for_status=lambda: None)
        fake = types.SimpleNamespace(Session=lambda: types.SimpleNamespace(get=lambda url, **_: resp('__csrf_magic" value="t"' if url.endswith("index.php") else "usernamefld"), post=lambda *a, **k: resp("after"), verify=True), RequestException=Exception)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(sys.modules, {"requests": fake}), mock.patch.object(pfexport, "resolve_password", lambda parser: "pw"), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(pfexport.main(["https://h", "--save-html-dir", tmp]), 1)
            self.assertEqual((Path(tmp) / "pf-backup.html").read_text(encoding="utf-8"), "usernamefld")
if __name__ == "__main__":
    unittest.main()
