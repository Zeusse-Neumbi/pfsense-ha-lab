"""Safety tests for harness/inject_fault.sh with PATH-stubbed virsh/ip/ssh.

Run: python3 -m unittest discover -s tools/tests -v
No VM, root, libvirt, or network access is required.
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "harness/inject_fault.sh"
URI = "qemu:///system"
DOMIFLIST = """\
 Interface   Type      Source    Model    MAC
-------------------------------------------------------
 vnet17      bridge    br-cloud  virtio   52:54:00:20:01:01
 vnet19      bridge    br-lan    virtio   52:54:00:20:01:02
 vnet21      bridge    br-sync   virtio   52:54:00:20:01:03
"""
STUB = r"""#!/usr/bin/env bash
printf '%s %s\n' "${0##*/}" "$*" >> "$STUB_LOG"
if [[ "${0##*/}" == "virsh" ]]; then
  case "$*" in
    *domiflist*) cat "$STUB_DOMIFLIST" ;;
    *domstate*) printf '%s\n' "${STUB_DOMSTATE:-running}" ;;
  esac
fi
exit 0
"""


class InjectFaultTests(unittest.TestCase):
    def run_script(self, *args, confirm=None, domiflist=DOMIFLIST,
                   domstate="running", env_extra=None):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        for name in ("virsh", "ip", "ssh"):
            stub = bin_dir / name
            stub.write_text(STUB, encoding="utf-8")
            stub.chmod(0o755)
        log = tmp / "calls.log"
        interfaces = tmp / "domiflist.txt"
        interfaces.write_text(domiflist, encoding="utf-8")
        env = os.environ.copy()
        for key in ("LAB_CONFIRM", "VIRSH_URI", "LAB_FW1", "LAB_SSH_USER"):
            env.pop(key, None)
        env.update({
            "PATH": f"{bin_dir}:{env['PATH']}",
            "STUB_LOG": str(log),
            "STUB_DOMIFLIST": str(interfaces),
            "STUB_DOMSTATE": domstate,
        })
        if confirm is not None:
            env["LAB_CONFIRM"] = confirm
        env.update(env_extra or {})
        result = subprocess.run(
            ["bash", str(SCRIPT), *args],
            capture_output=True, text=True, env=env, check=False,
        )
        calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        return result, calls

    def assert_read_only(self, calls):
        for call in calls:
            self.assertRegex(call, rf"^virsh -c {URI} (domiflist|domstate) fw1$")

    def test_dry_run_power_actions_change_nothing(self):
        result, calls = self.run_script("poweroff-fw1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"[dry-run] virsh -c {URI} destroy fw1", result.stdout)
        self.assertEqual(calls, [])

    def test_dry_run_planned_uses_batch_ssh_and_env_overrides(self):
        env = {"LAB_FW1": "10.0.0.1", "LAB_SSH_USER": "root"}
        result, calls = self.run_script("planned-fw1", env_extra=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "[dry-run] ssh -o BatchMode=yes -o ConnectTimeout=10 "
            "-o StrictHostKeyChecking=yes root@10.0.0.1 "
            "/usr/local/sbin/pfSsh.php playback enablecarpmaint",
            result.stdout,
        )
        self.assertEqual(calls, [])

    def test_dry_run_tap_actions_resolve_read_only(self):
        for action, tap in (("fw1-wan-down", "vnet17"),
                            ("fw1-lan-down", "vnet19"),
                            ("fw1-sync-down", "vnet21")):
            with self.subTest(action=action):
                result, calls = self.run_script(action)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"[dry-run] ip link set {tap} down", result.stdout)
                self.assert_read_only(calls)

    def test_dry_run_fw1_up_resolves_all_taps_without_start(self):
        result, calls = self.run_script("fw1-up")
        self.assertEqual(result.returncode, 0, result.stderr)
        for tap in ("vnet17", "vnet19", "vnet21"):
            self.assertIn(f"[dry-run] ip link set {tap} up", result.stdout)
        self.assertNotIn("start", result.stdout)
        self.assert_read_only(calls)

    def test_apply_requires_confirmation_before_any_command(self):
        result, calls = self.run_script("--apply", "fw1-lan-down")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("LAB_CONFIRM=YES", result.stderr)
        self.assertEqual(calls, [])

    def test_apply_tap_down_and_poweroff(self):
        result, calls = self.run_script("--apply", "fw1-lan-down", confirm="YES")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [f"virsh -c {URI} domiflist fw1",
                                 "ip link set vnet19 down"])
        result, calls = self.run_script("--apply", "poweroff-fw1", confirm="YES")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [f"virsh -c {URI} destroy fw1"])

    def test_apply_planned_ssh_exact_arguments(self):
        result, calls = self.run_script("--apply", "planned-fw1", confirm="YES")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [
            "ssh -o BatchMode=yes -o ConnectTimeout=10 "
            "-o StrictHostKeyChecking=yes admin@10.10.20.252 "
            "/usr/local/sbin/pfSsh.php playback enablecarpmaint",
        ])

    def test_tap_lookup_failure_fails_closed(self):
        no_lan = DOMIFLIST.replace("52:54:00:20:01:02", "52:54:00:aa:bb:cc")
        for args, confirm in ((("fw1-lan-down",), None),
                              (("--apply", "fw1-lan-down"), "YES")):
            with self.subTest(args=args):
                result, calls = self.run_script(*args, confirm=confirm, domiflist=no_lan)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("no tap found", result.stderr)
                self.assertFalse([c for c in calls if c.startswith("ip ")], calls)
                self.assertTrue(all(c.startswith("virsh ") for c in calls), calls)

    def test_fw1_up_apply_starts_domain_then_brings_taps_up(self):
        result, calls = self.run_script("--apply", "fw1-up", confirm="YES",
                                       domstate="shut off")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [
            f"virsh -c {URI} domstate fw1",
            f"virsh -c {URI} start fw1",
            f"virsh -c {URI} domiflist fw1",
            f"virsh -c {URI} domiflist fw1",
            f"virsh -c {URI} domiflist fw1",
            "ip link set vnet17 up",
            "ip link set vnet19 up",
            "ip link set vnet21 up",
        ])

    def test_fw1_up_running_skips_start_and_missing_tap_is_atomic(self):
        result, calls = self.run_script("--apply", "fw1-up", confirm="YES")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(f"virsh -c {URI} start fw1", calls)
        self.assertEqual([c for c in calls if c.startswith("ip ")], [
            "ip link set vnet17 up", "ip link set vnet19 up",
            "ip link set vnet21 up",
        ])
        no_sync = DOMIFLIST.replace("52:54:00:20:01:03", "52:54:00:aa:bb:cc")
        result, calls = self.run_script("--apply", "fw1-up", confirm="YES",
                                       domiflist=no_sync)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse([c for c in calls if c.startswith("ip ")], calls)

    def test_help_unknown_action_and_extra_arguments(self):
        for args in (("help",), ("bogus",), ()):
            with self.subTest(args=args):
                result, _ = self.run_script(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Usage: inject_fault.sh", result.stdout)
                self.assertIn("fw1-lan-down", result.stdout)
        result, _ = self.run_script("fw1-lan-down", "extra")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unexpected extra arguments", result.stderr)


if __name__ == "__main__":
    unittest.main()
