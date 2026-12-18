"""Steady-state gate tests with PATH-stubbed virsh/ssh/ping/docker.

Run: python3 -m unittest discover -s tools/tests -v
No VM, root, libvirt, SSH, or network access is required.
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "harness/check_steady_state.sh"
URI = "qemu:///system"

STUB_VIRSH = r"""#!/usr/bin/env bash
printf 'virsh %s\n' "$*" >> "$STUB_LOG"
case "$*" in
  *"domstate fw1"*) printf '%s\n' "${STUB_FW1_STATE:-running}" ;;
  *"domstate fw2"*) printf '%s\n' "${STUB_FW2_STATE:-running}" ;;
  *) echo "unexpected virsh stub invocation: $*" >&2; exit 9 ;;
esac
"""
STUB_SSH = r"""#!/usr/bin/env bash
printf 'ssh %s\n' "$*" >> "$STUB_LOG"
if [[ "$*" == *"@10.10.20.252 "* && "${STUB_SSH_FAIL_FW1:-0}" != "0" ]]; then
  exit 255
fi
if [[ "$*" == *"@10.10.20.253 "* && "${STUB_SSH_FAIL_FW2:-0}" != "0" ]]; then
  exit 255
fi
case "$*" in
  *"@10.10.20.252 "*) cat "$STUB_FW1_OUT" ;;
  *"@10.10.20.253 "*) cat "$STUB_FW2_OUT" ;;
  *) echo "unexpected ssh stub host: $*" >&2; exit 9 ;;
esac
"""
STUB_PING = r"""#!/usr/bin/env bash
printf 'ping %s\n' "$*" >> "$STUB_LOG"
if [[ "${STUB_PING_FAIL:-0}" == "0" ]]; then
  echo "20 packets transmitted, 20 received, 0% packet loss, time 19000ms"
  exit 0
fi
echo "20 packets transmitted, 19 received, 5% packet loss, time 19000ms"
exit 1
"""
STUB_DOCKER = r"""#!/usr/bin/env bash
printf 'docker %s\n' "$*" >> "$STUB_LOG"
exit 0
"""


def snapshot(role="MASTER", local_ip="172.16.20.1", peer_ip="172.16.20.2",
             ids=("00000001", "00000002"), syncdev="vtnet2", syncok="1",
             kea="active", listener=True, established=True,
             hasync=None, include_syncdev=True):
    sock = []
    if listener:
        sock.append(f"root    kea-dhcp4  50124 25 tcp4  {local_ip}:8765      *:*")
    if established:
        sock.append(
            f"root    kea-dhcp4  50124 29 tcp4  {local_ip}:45486     {peer_ip}:8765"
        )
    lines = [
        "__CARP0__",
        f"\tcarp: {role} vhid 2 advbase 1 advskew 1",
        "__CARP1__",
        f"\tcarp: {role} vhid 1 advbase 1 advskew 1",
        "__PFSYNC_IDS__",
        "Creator IDs:",
        *ids,
        "__PFSYNC_IF__",
    ]
    if include_syncdev:
        lines.append(
            f"\tsyncdev: {syncdev} syncpeer: {peer_ip} maxupd: 128 defer: off version: 1500"
        )
    else:
        lines.append(f"\tsyncpeer: {peer_ip} maxupd: 128 defer: off version: 1500")
    lines += [
        f"\tsyncok: {syncok}",
        "__KEA__",
        f"DHCPv4 server: {kea}",
        "DHCPv6 server: inactive",
        "__SOCK__",
        *sock,
    ]
    if hasync is not None:
        lines += ["__HASYNC__", hasync]
    lines += ["__END__", ""]
    return "\n".join(lines)


HEALTHY_FW1 = snapshot()
HEALTHY_FW2 = snapshot(role="BACKUP", local_ip="172.16.20.2",
                       peer_ip="172.16.20.1")


class SteadyStateTests(unittest.TestCase):
    def run_script(self, *args, fw1=HEALTHY_FW1, fw2=HEALTHY_FW2,
                   env_extra=None, omit_tools=(), minimal_path=False):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        stubs = {
            "virsh": STUB_VIRSH, "ssh": STUB_SSH,
            "ping": STUB_PING, "docker": STUB_DOCKER,
        }
        for name, content in stubs.items():
            if name in omit_tools:
                continue
            path = bin_dir / name
            path.write_text(content, encoding="utf-8")
            path.chmod(0o755)
        for name in ("awk", "grep", "tr", "sort"):
            real = shutil.which(name)
            if real:
                (bin_dir / name).symlink_to(real)
        log = tmp / "calls.log"
        fw1_file = tmp / "fw1.txt"
        fw2_file = tmp / "fw2.txt"
        fw1_file.write_text(fw1, encoding="utf-8")
        fw2_file.write_text(fw2, encoding="utf-8")
        env = os.environ.copy()
        for key in ("LAB_FW1", "LAB_FW2", "LAB_SSH_USER", "VIRSH_URI",
                    "STEADY_STATE_PING_COUNT", "STEADY_STATE_PING_INTERVAL",
                    "STEADY_STATE_PING_TIMEOUT", "STEADY_STATE_PFSYNC"):
            env.pop(key, None)
        if minimal_path:
            env["PATH"] = str(bin_dir)
        else:
            env["PATH"] = f"{bin_dir}:{env['PATH']}"
        env.update({
            "STUB_LOG": str(log),
            "STUB_FW1_OUT": str(fw1_file),
            "STUB_FW2_OUT": str(fw2_file),
        })
        env.update(env_extra or {})
        result = subprocess.run(
            ["/bin/bash", str(SCRIPT), *args],
            capture_output=True, text=True, env=env, check=False,
        )
        calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        return result, calls

    def assert_failure(self, result, needle):
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(needle, result.stderr + result.stdout)

    def test_healthy_state_passes_and_makes_only_read_only_calls(self):
        result, calls = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("steady-state: OK", result.stdout)
        self.assertIn("PASS FW1 CARP WAN vhid2 MASTER", result.stdout)
        self.assertIn("PASS FW2 CARP LAN vhid1 BACKUP", result.stdout)
        self.assertIn("PASS FW1 pfsync Creator IDs 1 and 2", result.stdout)
        self.assertIn("PASS FW2 pfsync0 syncdev vtnet2 syncpeer 172.16.20.1 syncok 1",
                      result.stdout)
        self.assertIn("PASS FW1 Kea DHCPv4 server active", result.stdout)
        self.assertIn("PASS FW2 Kea HA peer session to 172.16.20.1:8765", result.stdout)
        self.assertIn("PASS LAN VIP 10.10.20.254 ping 20/20 (0% loss, interval 1s)",
                      result.stdout)
        ssh_calls = [c for c in calls if c.startswith("ssh ")]
        self.assertEqual(len(ssh_calls), 2)
        for call in ssh_calls:
            self.assertIn("-o BatchMode=yes", call)
            self.assertIn("-o ConnectTimeout=10", call)
            self.assertIn("-o StrictHostKeyChecking=yes", call)
        self.assertTrue(any("@10.10.20.252 " in c for c in ssh_calls))
        self.assertTrue(any("@10.10.20.253 " in c for c in ssh_calls))
        self.assertIn("ping -c 20 -i 1 -W 2 10.10.20.254", calls)
        self.assertEqual([c for c in calls if c.startswith("virsh ")],
                         [f"virsh -c {URI} domstate fw1",
                          f"virsh -c {URI} domstate fw2"])
        for call in calls:
            self.assertNotRegex(call, r"destroy|start|domif-setlink|domiflist|define")

    def test_ping_env_overrides(self):
        env = {"STEADY_STATE_PING_COUNT": "2",
               "STEADY_STATE_PING_INTERVAL": "0.1",
               "STEADY_STATE_PING_TIMEOUT": "3"}
        result, calls = self.run_script(env_extra=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ping -c 2 -i 0.1 -W 3 10.10.20.254", calls)

    def test_carp_role_and_init_failures(self):
        cases = [
            (snapshot(role="BACKUP"), HEALTHY_FW2, "FAIL FW1 CARP WAN vhid2"),
            (HEALTHY_FW1, snapshot(role="MASTER", local_ip="172.16.20.2",
                                   peer_ip="172.16.20.1"),
             "FAIL FW2 CARP LAN vhid1"),
            (snapshot(role="INIT"), HEALTHY_FW2, "FAIL FW1 CARP WAN vhid2"),
        ]
        for fw1, fw2, needle in cases:
            with self.subTest(needle=needle):
                result, _ = self.run_script(fw1=fw1, fw2=fw2)
                self.assert_failure(result, needle)

    def test_pfsync_off_mode_checks_disabled_config_and_inactive_interface(self):
        fw1_off = snapshot(role="MASTER", hasync="off", include_syncdev=False)
        fw2_off = snapshot(role="BACKUP", local_ip="172.16.20.2",
                           peer_ip="172.16.20.1", hasync="off",
                           include_syncdev=False)
        result, _ = self.run_script(env_extra={"STEADY_STATE_PFSYNC": "off"},
                                    fw1=fw1_off, fw2=fw2_off)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PASS FW1 pfsync disabled in config", result.stdout)
        self.assertIn("PASS FW2 pfsync0 inactive (no syncdev; pfsync off)",
                      result.stdout)
        self.assertNotIn("pfsync Creator IDs", result.stdout)
        bad_cfg = snapshot(role="MASTER", hasync="on", include_syncdev=False)
        result, _ = self.run_script(env_extra={"STEADY_STATE_PFSYNC": "off"},
                                    fw1=bad_cfg, fw2=fw2_off)
        self.assert_failure(result, "FAIL FW1 pfsync config is not disabled")
        active = snapshot(role="MASTER", hasync="off")
        result, _ = self.run_script(env_extra={"STEADY_STATE_PFSYNC": "off"},
                                    fw1=active, fw2=fw2_off)
        self.assert_failure(result, "FAIL FW1 pfsync0 is still active")

    def test_pfsync_id_syncdev_syncpeer_and_syncok_failures(self):
        cases = [
            (snapshot(ids=("00000002",)), HEALTHY_FW2, "FAIL FW1 pfsync Creator IDs"),
            (HEALTHY_FW1, snapshot(role="BACKUP", local_ip="172.16.20.2",
                                   peer_ip="172.16.20.1",
                                   ids=("00000001", "00000003")),
             "FAIL FW2 pfsync Creator IDs"),
            (snapshot(syncok="0"), HEALTHY_FW2, "FAIL FW1 pfsync0 not healthy"),
            (snapshot(syncdev="vtnet1"), HEALTHY_FW2, "FAIL FW1 pfsync0 not healthy"),
            (HEALTHY_FW1, snapshot(role="BACKUP", local_ip="172.16.20.2",
                                   peer_ip="172.16.20.9"),
             "FAIL FW2 pfsync0 not healthy"),
        ]
        for fw1, fw2, needle in cases:
            with self.subTest(needle=needle):
                result, _ = self.run_script(fw1=fw1, fw2=fw2)
                self.assert_failure(result, needle)

    def test_kea_inactive_listener_and_session_failures(self):
        cases = [
            (snapshot(kea="inactive"), HEALTHY_FW2, "FAIL FW1 Kea DHCPv4 server is not active"),
            (HEALTHY_FW1, snapshot(role="BACKUP", local_ip="172.16.20.2",
                                   peer_ip="172.16.20.1", listener=False),
             "FAIL FW2 Kea TCP 8765 listener missing"),
            (snapshot(established=False), HEALTHY_FW2,
             "FAIL FW1 Kea HA peer session to 172.16.20.2:8765 missing"),
        ]
        for fw1, fw2, needle in cases:
            with self.subTest(needle=needle):
                result, _ = self.run_script(fw1=fw1, fw2=fw2)
                self.assert_failure(result, needle)

    def test_ping_failure_or_loss_fails(self):
        result, calls = self.run_script(env_extra={"STUB_PING_FAIL": "1"})
        self.assert_failure(result, "FAIL LAN VIP 10.10.20.254 ping failed")
        self.assertIn("ping -c 20 -i 1 -W 2 10.10.20.254", calls)

    def test_domain_state_and_ssh_failures_fail_closed(self):
        result, calls = self.run_script(env_extra={"STUB_FW1_STATE": "shut off"})
        self.assert_failure(result, "FAIL domain fw1 is 'shut off'")
        self.assertFalse([c for c in calls if c.startswith(("ssh ", "ping "))], calls)
        result, calls = self.run_script(env_extra={"STUB_SSH_FAIL_FW1": "1"})
        self.assert_failure(result, "FAIL SSH to fw1")
        self.assertIn("FAIL FW1 CARP WAN vhid2 is 'missing'", result.stderr)
        result, _ = self.run_script(env_extra={"STUB_SSH_FAIL_FW2": "1"})
        self.assert_failure(result, "FAIL SSH to fw2")

    def test_missing_tool_exits_2_without_mutations(self):
        result, calls = self.run_script(omit_tools=("ping",), minimal_path=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("FAIL required tool missing: ping", result.stderr)
        self.assertEqual(calls, [])

    def test_help_unknown_arguments_and_invalid_env(self):
        result, _ = self.run_script("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Usage: check_steady_state.sh", result.stdout)
        for args in (("bogus",), ("--help", "extra")):
            result, _ = self.run_script(*args)
            self.assertEqual(result.returncode, 2)
        for env in ({"STEADY_STATE_PING_COUNT": "abc"},
                    {"STEADY_STATE_PING_COUNT": "0"},
                    {"STEADY_STATE_PING_INTERVAL": "x"},
                    {"STEADY_STATE_PING_TIMEOUT": "0"},
                    {"STEADY_STATE_PFSYNC": "maybe"}):
            result, _ = self.run_script(env_extra=env)
            self.assertEqual(result.returncode, 2, env)


if __name__ == "__main__":
    unittest.main()
