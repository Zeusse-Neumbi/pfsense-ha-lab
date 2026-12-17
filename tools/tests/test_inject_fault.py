"""Safety tests for harness/inject_fault.sh with PATH-stubbed virsh/ssh.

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
WAN = "52:54:00:20:01:01"
LAN = "52:54:00:20:01:02"
SYNC = "52:54:00:20:01:03"
STUB = r"""#!/usr/bin/env bash
printf '%s %s\n' "${0##*/}" "$*" >> "$STUB_LOG"
if [[ "${0##*/}" == "virsh" ]]; then
  case "$*" in
    *domstate*)
      if [[ "${STUB_DOMSTATE_RC:-0}" != "0" ]]; then
        echo "virsh stubbed failure" >&2
        exit "$STUB_DOMSTATE_RC"
      fi
      printf '%s\n' "${STUB_DOMSTATE:-running}" ;;
  esac
fi
exit 0
"""


class InjectFaultTests(unittest.TestCase):
    def run_script(self, *args, confirm=None, domstate="running",
                   domstate_rc="0", env_extra=None):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        for name in ("virsh", "ssh"):
            stub = bin_dir / name
            stub.write_text(STUB, encoding="utf-8")
            stub.chmod(0o755)
        log = tmp / "calls.log"
        env = os.environ.copy()
        for key in ("LAB_CONFIRM", "VIRSH_URI", "LAB_FW1", "LAB_SSH_USER"):
            env.pop(key, None)
        env.update({
            "PATH": f"{bin_dir}:{env['PATH']}",
            "STUB_LOG": str(log),
            "STUB_DOMSTATE": domstate,
            "STUB_DOMSTATE_RC": domstate_rc,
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

    def test_dry_run_link_actions_print_libvirt_commands_without_calls(self):
        for action, mac in (("fw1-wan-down", WAN), ("fw1-lan-down", LAN),
                            ("fw1-sync-down", SYNC)):
            with self.subTest(action=action):
                result, calls = self.run_script(action)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(
                    f"[dry-run] virsh -c {URI} domif-setlink fw1 {mac} down",
                    result.stdout,
                )
                self.assertEqual(calls, [])

    def test_dry_run_fw1_up_running_prints_link_up_without_start(self):
        result, calls = self.run_script("fw1-up")
        self.assertEqual(result.returncode, 0, result.stderr)
        for mac in (WAN, LAN, SYNC):
            self.assertIn(
                f"[dry-run] virsh -c {URI} domif-setlink fw1 {mac} up",
                result.stdout,
            )
        self.assertNotIn(" start fw1", result.stdout)
        self.assertEqual(calls, [f"virsh -c {URI} domstate fw1"])

    def test_dry_run_fw1_up_shut_off_prints_start_and_links(self):
        result, calls = self.run_script("fw1-up", domstate="shut off")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"[dry-run] virsh -c {URI} start fw1", result.stdout)
        for mac in (WAN, LAN, SYNC):
            self.assertIn(
                f"[dry-run] virsh -c {URI} domif-setlink fw1 {mac} up",
                result.stdout,
            )
        self.assertEqual(calls, [f"virsh -c {URI} domstate fw1"])

    def test_apply_requires_confirmation_before_any_command(self):
        result, calls = self.run_script("--apply", "fw1-lan-down")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("LAB_CONFIRM=YES", result.stderr)
        self.assertEqual(calls, [])

    def test_apply_link_down_and_poweroff(self):
        result, calls = self.run_script("--apply", "fw1-lan-down", confirm="YES")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [f"virsh -c {URI} domif-setlink fw1 {LAN} down"])
        result, calls = self.run_script("--apply", "fw1-wan-down", confirm="YES")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [f"virsh -c {URI} domif-setlink fw1 {WAN} down"])
        result, calls = self.run_script("--apply", "fw1-sync-down", confirm="YES")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [f"virsh -c {URI} domif-setlink fw1 {SYNC} down"])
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

    def test_fw1_up_apply_starts_domain_then_brings_all_links_up(self):
        result, calls = self.run_script("--apply", "fw1-up", confirm="YES",
                                        domstate="shut off")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [
            f"virsh -c {URI} domstate fw1",
            f"virsh -c {URI} start fw1",
            f"virsh -c {URI} domif-setlink fw1 {WAN} up",
            f"virsh -c {URI} domif-setlink fw1 {LAN} up",
            f"virsh -c {URI} domif-setlink fw1 {SYNC} up",
        ])

    def test_fw1_up_running_skips_start(self):
        result, calls = self.run_script("--apply", "fw1-up", confirm="YES")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(f"virsh -c {URI} start fw1", calls)
        self.assertEqual(calls, [
            f"virsh -c {URI} domstate fw1",
            f"virsh -c {URI} domif-setlink fw1 {WAN} up",
            f"virsh -c {URI} domif-setlink fw1 {LAN} up",
            f"virsh -c {URI} domif-setlink fw1 {SYNC} up",
        ])

    def test_fw1_up_fails_closed_on_virsh_state_error_or_unknown_state(self):
        result, calls = self.run_script("--apply", "fw1-up", confirm="YES",
                                        domstate_rc="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls, [f"virsh -c {URI} domstate fw1"])
        result, calls = self.run_script("--apply", "fw1-up", confirm="YES",
                                        domstate="paused")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("expected running or shut off", result.stderr)
        self.assertEqual(calls, [f"virsh -c {URI} domstate fw1"])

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
