#!/usr/bin/python3
"""Golden-state automation for the bilingual pfSense HA lab (M1, issue #10).

This tool drives the already-defined FW1/FW2 libvirt domains through the
M1 "golden state" sequence:

    start -> verify -> export-configs -> snapshot

It never creates bridges, shims, disks, or domains, never uses sudo, and
never writes a pfSense ``config.xml`` into the git repository: config
backups go to ``$XDG_DATA_HOME/pfsense-ha-lab/backups/<UTC timestamp>/``
(default ``~/.local/share/pfsense-ha-lab/backups/...``, mode 0700,
files 0600, written atomically) and only their SHA-256 hashes are meant
for the build log. Run it with ``/usr/bin/python3`` (the host
``python3`` may resolve to a Sage interpreter without paramiko /
requests). TLS to the self-signed GUIs is unverified unless
``--ca-file`` is given or a validated
``REQUESTS_CA_BUNDLE``/``CURL_CA_BUNDLE`` environment bundle is set
(a loud warning is printed only when neither is present). SSH
verification defaults to RejectPolicy: seed
``~/.ssh/known_hosts`` with ``ssh-keyscan``/an OpenSSH login first, or
pass ``verify --auto-add-host-key`` for explicit first-contact TOFU.

Subcommands:
  start           Verify host bridges/shims exist, start fw1/fw2 if shut
                  off, wait for both HTTPS GUIs to answer HTTP 200.
  verify          Strict checks: domains running, GUI HTTP 200, ping,
                  NIC bridge order (WAN/LAN/SYNC), and -- when
                  PFSENSE_PASSWORD is set -- SSH hostname/interface-IP
                  assertions. Exits non-zero on any mismatch, and 2
                  when SSH checks are skipped without --allow-skip-ssh.
  export-configs  Log in to both GUIs (CSRF), download config.xml for
                  both nodes, validate XML, write SHA256SUMS +
                  manifest.json into a private backup directory.
  snapshot        Idempotently create the golden snapshots fw1-clean,
                  fw2-clean and fw-clean. Running VMs are gracefully
                  shut down first (disk-only snapshots); VMs are left
                  shut off afterwards.
  status          Read-only summary (domains, NIC bridges, snapshots,
                  bridges/shims, GUI reachability).

Environment:
  PFSENSE_USER                  GUI/SSH user (default: admin)
  PFSENSE_PASSWORD              GUI/SSH password (required for
                                export-configs and for SSH verify;
                                never pass it on the command line)
  PFSENSE_HA_ALLOW_BACKUP_IN_REPO=1
                                Exceptionally allow export-configs to
                                write inside a git working tree.
  REQUESTS_CA_BUNDLE / CURL_CA_BUNDLE
                                CA bundle file or CA directory used
                                to verify GUI TLS when --ca-file is
                                omitted (validated before any
                                privileged request; --ca-file, also a
                                file or directory, wins when both are
                                given).

Requirements: Python 3.10+ (stdlib only, except: ``requests`` for
export-configs and ``paramiko`` for SSH verify, imported lazily so
start/verify/status work without them when SSH is skipped).
Install e.g. with ``sudo apt install python3-requests python3-paramiko``
or ``/usr/bin/python3 -m pip install --user requests paramiko``; run
this script as ``/usr/bin/python3 infra/kvm/golden/golden.py ...``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import warnings
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

VIRSH_URI = "qemu:///system"

# NIC order is contractual (XMLRPC sync assumes it): WAN, LAN, SYNC.
EXPECTED_BRIDGES = ("br-cloud", "br-lan", "br-sync")
# Host links that must already exist (created by issue #9, not by us).
REQUIRED_HOST_LINKS = ("br-cloud", "br-lan", "br-sync", "cloud-shim", "lan-shim")

def default_backup_base() -> Path:
    """``$XDG_DATA_HOME/pfsense-ha-lab/backups`` (default ~/.local/share/...)."""
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "share"
    return base / "pfsense-ha-lab" / "backups"


# Kept for compatibility; prefer default_backup_base() (XDG-aware, dynamic).
DEFAULT_BACKUP_BASE = Path.home() / ".local" / "share" / "pfsense-ha-lab" / "backups"
ALLOW_IN_REPO_ENV = "PFSENSE_HA_ALLOW_BACKUP_IN_REPO"

_TLS_WARNING_ISSUED = False


def warn_unverified_tls() -> None:
    """Loud, once-per-process warning when GUI TLS is not verified."""
    global _TLS_WARNING_ISSUED
    if _TLS_WARNING_ISSUED:
        return
    _TLS_WARNING_ISSUED = True
    print(
        "WARNING: TLS verification DISABLED for the lab GUIs "
        "(self-signed certificates, verify=False); pass --ca-file "
        "or set REQUESTS_CA_BUNDLE/CURL_CA_BUNDLE to verify the GUI "
        "certificate",
        file=sys.stderr,
    )


CA_ENV_VARS = ("REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE")


def env_ca_bundle(environ=None) -> str | None:
    """Validated CA bundle from the environment, or ``None``.

    Mirrors Requests precedence (``REQUESTS_CA_BUNDLE`` before
    ``CURL_CA_BUNDLE``): the first non-empty variable wins. A set
    variable must point at an existing readable regular file *or*
    an existing readable directory: Requests/urllib3 accept a
    directory as ``verify`` (a CA directory / capath), and setups
    prepared that way worked before this validation existed, so
    they keep working. Anything else (nonexistent, unreadable, or
    neither file nor directory) raises ``GoldenError`` so an
    explicitly configured trust bundle is never silently ignored
    in favour of unverified TLS.
    """
    env = os.environ if environ is None else environ
    for name in CA_ENV_VARS:
        value = env.get(name)
        if not value:
            continue
        candidate = Path(value).expanduser()
        if not os.access(candidate, os.R_OK) or not (
            candidate.is_file() or candidate.is_dir()
        ):
            raise GoldenError(
                f"{name} is set to {value!r} but is not an existing "
                "readable file or directory; fix it or unset it "
                "(refusing to silently ignore an explicitly "
                "configured CA bundle)"
            )
        return str(candidate)
    return None


def resolve_ca_verify(
    ca_file: Path | str | None, environ=None
) -> str | bool:
    """Per-request ``verify``: explicit ``--ca-file`` wins, else a
    validated environment bundle, else ``False`` (the historical
    unverified lab behaviour, with a loud warning at the call site)."""
    if ca_file:
        return str(ca_file)
    env_bundle = env_ca_bundle(environ)
    return env_bundle if env_bundle is not None else False


def ssl_context_for(ca_file: Path | str | None) -> ssl.SSLContext:
    """Verified context for --ca-file or a validated environment
    bundle, else unverified (+ loud warning).

    A selected bundle that is a directory is loaded as ``capath``
    (the stdlib equivalent of the CA directory Requests/urllib3
    accept as ``verify``); a regular file is loaded as ``cafile``.
    """
    selected = str(ca_file) if ca_file else env_ca_bundle()
    if selected is not None:
        candidate = Path(selected).expanduser()
        if candidate.is_dir():
            return ssl.create_default_context(capath=str(candidate))
        return ssl.create_default_context(cafile=str(candidate))
    warn_unverified_tls()
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def positive_int(value: str) -> int:
    """argparse type: an integer strictly greater than zero."""
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid integer value: {value}") from None
    if number <= 0:
        raise argparse.ArgumentTypeError(f"value must be positive: {value}")
    return number


def read_channels(stdout, stderr, channel=None) -> tuple[bytes, bytes]:
    """Drain stdout/stderr concurrently (avoids pipe-buffer deadlock).

    If either reader fails, close the shared channel so the other
    reader unblocks instead of hanging the join, join both readers,
    then re-raise the first failure. The same closing happens when
    Ctrl-C (``KeyboardInterrupt``) interrupts a join, so the
    caller's ``finally: client.close()`` runs instead of non-daemon
    readers keeping the process alive until EOF/timeout.
    """
    if channel is None:
        channel = getattr(stdout, "channel", None) or getattr(
            stderr, "channel", None
        )
    chunks: dict[str, bytes] = {}
    errors: dict[str, BaseException] = {}

    def drain(name: str, stream) -> None:
        try:
            chunks[name] = stream.read()
        except BaseException as exc:  # noqa: BLE001 - re-raised in caller
            errors[name] = exc

    threads = [
        threading.Thread(target=drain, args=("stdout", stdout)),
        threading.Thread(target=drain, args=("stderr", stderr)),
    ]
    def close_channel() -> None:
        if channel is not None:
            try:
                channel.close()
            except Exception:  # noqa: BLE001 - readers are joined anyway
                pass

    for thread in threads:
        thread.start()
    interrupted: BaseException | None = None
    try:
        while any(thread.is_alive() for thread in threads):
            for thread in threads:
                thread.join(timeout=0.1)
            if errors:
                break
    except BaseException as exc:  # Ctrl-C during a join, or any failure
        interrupted = exc
    if errors or interrupted is not None:
        close_channel()
    for thread in threads:
        while thread.is_alive():
            try:
                thread.join(timeout=0.1)
            except KeyboardInterrupt as exc:
                if interrupted is None:
                    interrupted = exc
                close_channel()
    if interrupted is not None:
        raise interrupted
    if errors:
        raise next(iter(errors.values()))
    return chunks.get("stdout", b""), chunks.get("stderr", b"")


def prepare_tofu_known_hosts(path: Path) -> None:
    """Create ``path`` (and its parent) for explicit first-contact TOFU.

    Paramiko records the known-hosts filename when loading and the
    AutoAdd policy then reloads it to save a newly accepted key; if
    the file does not exist that save fails again. Creating the
    private directory (0700) and an empty file (0600) first — only
    when missing, never truncating or chmodding a pre-existing file —
    makes ``verify --auto-add-host-key`` work with no known_hosts yet.
    Callers swallow OSError so SSH setup fails loudly below.
    """
    existed = path.exists()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if existed:
        return
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.fchmod(fd, 0o600)
    finally:
        os.close(fd)


@dataclass(frozen=True)
class Node:
    name: str  # libvirt domain name, also the pfSense hostname
    wan_ip: str  # vtnet0
    lan_ip: str  # vtnet1 (GUI address)
    sync_ip: str  # vtnet2

    @property
    def gui_url(self) -> str:
        return f"https://{self.lan_ip}/"


NODES: tuple[Node, ...] = (
    Node(name="fw1", wan_ip="10.10.10.11", lan_ip="10.10.20.252", sync_ip="172.16.20.1"),
    Node(name="fw2", wan_ip="10.10.10.12", lan_ip="10.10.20.253", sync_ip="172.16.20.2"),
)

# (domain, snapshot name, description) in creation order.
SNAPSHOT_PLAN: tuple[tuple[str, str, str], ...] = (
    (
        "fw1",
        "fw1-clean",
        "Golden per-node base config FW1: WAN 10.10.10.11/24 LAN "
        "10.10.20.252/24 SYNC 172.16.20.1/30 (M1 #10, verified state)",
    ),
    (
        "fw2",
        "fw2-clean",
        "Golden per-node base config FW2: WAN 10.10.10.12/24 LAN "
        "10.10.20.253/24 SYNC 172.16.20.2/30 (M1 #10, verified state)",
    ),
    (
        "fw1",
        "fw-clean",
        "Golden pair checkpoint FW1 side: identical NIC order "
        "WAN/LAN/SYNC, unique per-node base IPs (M1 #10)",
    ),
    (
        "fw2",
        "fw-clean",
        "Golden pair checkpoint FW2 side: identical NIC order "
        "WAN/LAN/SYNC, unique per-node base IPs (M1 #10)",
    ),
)


class GoldenError(RuntimeError):
    """User-facing failure; message is printed by main() and exits 1."""


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------


def run_cmd(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, capture_output=True, text=True, check=False)


def virsh(*args: str) -> subprocess.CompletedProcess[str]:
    if shutil.which("virsh") is None:
        raise GoldenError("`virsh` not found in PATH; install libvirt-client first.")
    return run_cmd(["virsh", "-c", VIRSH_URI, *args])


def domstate(domain: str) -> str:
    """Return the libvirt state of `domain` or raise GoldenError."""
    result = virsh("domstate", domain)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise GoldenError(
            f"domain '{domain}' is not defined on {VIRSH_URI} "
            f"(or virsh failed): {detail}. Define the FW1/FW2 domains "
            "first (see infra/kvm/README.en.md)."
        )
    return result.stdout.strip()


def try_domstate(domain: str) -> str | None:
    result = virsh("domstate", domain)
    return result.stdout.strip() if result.returncode == 0 else None


def host_link_exists(name: str) -> bool:
    if shutil.which("ip") is None:
        raise GoldenError("`ip` (iproute2) not found in PATH.")
    return run_cmd(["ip", "link", "show", name]).returncode == 0


def gui_check(
    url: str, timeout: float = 5.0, ca_file: Path | str | None = None
) -> tuple[bool, str]:
    """GET url; return (reachable_200, detail).

    TLS is verified against ``ca_file`` when given, else against a
    validated REQUESTS_CA_BUNDLE/CURL_CA_BUNDLE environment bundle;
    only when neither is present is it unverified (loud warning,
    once per process).
    """
    request = urllib.request.Request(
        url, headers={"User-Agent": "pfsense-ha-lab golden.py"}
    )
    context = ssl_context_for(ca_file)
    try:
        with urllib.request.urlopen(  # noqa: S310 - fixed lab URLs only
            request, timeout=timeout, context=context
        ) as response:
            response.read(1024)
            return response.status == 200, f"HTTP {response.status}"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        return False, f"unreachable: {reason}"


def parse_domiflist_sources(output: str) -> list[str]:
    """Bridge/network source column of `virsh domiflist`, in NIC order."""
    sources: list[str] = []
    for line in output.splitlines():
        stripped = line.strip()
        # Skip blank lines, the header, and the all-dashes separator.
        # (Data rows for a shut-off domain start with a lone "-"
        # interface column, so they must not be skipped.)
        if (
            not stripped
            or set(stripped) == {"-"}
            or stripped.startswith("Interface")
        ):
            continue
        tokens = stripped.split()
        if len(tokens) >= 3:
            sources.append(tokens[2])
    return sources


def nic_bridges(domain: str) -> list[str]:
    result = virsh("domiflist", domain)
    if result.returncode != 0:
        raise GoldenError(
            f"could not list interfaces of '{domain}': "
            f"{(result.stderr or result.stdout).strip()}"
        )
    return parse_domiflist_sources(result.stdout)


def snapshot_names(domain: str) -> list[str]:
    result = virsh("snapshot-list", domain, "--name")
    if result.returncode != 0:
        raise GoldenError(
            f"could not list snapshots of '{domain}': "
            f"{(result.stderr or result.stdout).strip()}"
        )
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def check_host_links() -> list[str]:
    """Return the list of missing required bridges/shims."""
    missing = []
    for link in REQUIRED_HOST_LINKS:
        exists = host_link_exists(link)
        print(f"  host link {link}: {'present' if exists else 'MISSING'}")
        if not exists:
            missing.append(link)
    return missing


def missing_links_error(missing: list[str]) -> GoldenError:
    return GoldenError(
        "required host bridges/shims are missing: "
        + ", ".join(missing)
        + ". The persistent host network (M1 #9) must be applied first; "
        "review infra/kvm/host-bridges.sh and its README, then apply it "
        "(e.g. `LAB_CONFIRM=YES sudo infra/kvm/host-bridges.sh --apply`, "
        "or the persistent mechanism chosen by #9). golden.py never "
        "creates host network devices itself."
    )


def ping(ip: str, timeout: float = 2.0) -> bool:
    if shutil.which("ping") is None:
        return False
    result = run_cmd(["ping", "-c", "1", "-W", str(int(timeout)), ip])
    return result.returncode == 0


# --------------------------------------------------------------------------
# start
# --------------------------------------------------------------------------


def wait_for_guis(timeout: int, ca_file: Path | None = None) -> bool:
    deadline = time.monotonic() + timeout
    pending = {node.name: node.gui_url for node in NODES}
    last_reported: dict[str, str] = {}
    while True:
        for name, url in list(pending.items()):
            ok, detail = gui_check(url, timeout=5.0, ca_file=ca_file)
            if ok:
                print(f"  {name} GUI {url}: HTTP 200")
                del pending[name]
            elif last_reported.get(name) != detail:
                print(f"  {name} GUI {url}: {detail} (waiting...)")
                last_reported[name] = detail
        if not pending:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(5.0)


def cmd_start(args: argparse.Namespace) -> int:
    print("== start: checking host bridges/shims ==")
    missing = check_host_links()
    if missing:
        raise missing_links_error(missing)

    for node in NODES:
        state = domstate(node.name)
        if state == "running":
            print(f"  {node.name}: already running")
        elif state == "shut off":
            print(f"  {node.name}: shut off, starting...")
            result = virsh("start", node.name)
            if result.returncode != 0:
                raise GoldenError(
                    f"`virsh start {node.name}` failed: "
                    f"{(result.stderr or result.stdout).strip()}"
                )
            print(f"  {node.name}: {result.stdout.strip()}")
        else:
            raise GoldenError(
                f"{node.name} is in unexpected state '{state}'; "
                f"resolve it manually (`virsh -c {VIRSH_URI} domstate "
                f"{node.name}`) before running start."
            )

    print(f"== start: waiting up to {args.timeout}s for both GUIs ==")
    if not wait_for_guis(args.timeout, ca_file=getattr(args, "ca_file", None)):
        states = ", ".join(
            f"{node.name}={try_domstate(node.name) or 'undefined'}" for node in NODES
        )
        raise GoldenError(
            f"GUIs did not answer HTTP 200 within {args.timeout}s. "
            f"Domain states: {states}. Check `virsh -c {VIRSH_URI} domstate "
            "fw1/fw2`, the LAN segment (lan-shim/br-lan), and the guest "
            "consoles (`virsh -c qemu:///system console fw1`)."
        )
    print("start: OK (fw1 and fw2 running, both GUIs answer HTTP 200)")
    return 0


# --------------------------------------------------------------------------
# verify
# --------------------------------------------------------------------------


def parse_ifconfig_inets(text: str) -> dict[str, list[str]]:
    """Map FreeBSD interface names to their IPv4 addresses."""
    interfaces: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.splitlines():
        header = re.match(r"^([A-Za-z0-9_-]+):\s", line)
        if header:
            current = header.group(1)
            interfaces.setdefault(current, [])
            continue
        inet = re.match(r"^\s+inet\s+(\d{1,3}(?:\.\d{1,3}){3})\b", line)
        if inet and current is not None:
            interfaces[current].append(inet.group(1))
    return interfaces


def ssh_check(
    node: Node,
    user: str,
    password: str,
    *,
    auto_add_host_key: bool = False,
) -> tuple[bool, list[str]]:
    """Assert hostname and vtnet0/1/2 IPv4 addresses over SSH.

    Host keys are verified against ``~/.ssh/known_hosts`` by default
    (RejectPolicy). Seed it first with ``ssh-keyscan`` / an OpenSSH
    login, or pass ``auto_add_host_key=True`` (CLI
    ``verify --auto-add-host-key``) for explicit lab TOFU.
    """
    details: list[str] = []
    try:
        import paramiko
    except ImportError:  # pragma: no cover - depends on host packages
        return False, [
            "paramiko is not installed; install it "
            "(`sudo apt install python3-paramiko` or "
            "`/usr/bin/python3 -m pip install --user paramiko`) or unset "
            "PFSENSE_PASSWORD and pass --allow-skip-ssh to skip SSH"
        ]

    client = paramiko.SSHClient()
    client.load_system_host_keys()
    known_hosts = Path(os.path.expanduser("~/.ssh/known_hosts"))
    if auto_add_host_key:
        try:
            prepare_tofu_known_hosts(known_hosts)
        except OSError:
            pass  # the connect below fails loudly instead
    try:
        client.load_host_keys(str(known_hosts))
    except OSError:
        pass  # RejectPolicy will fail loudly for unknown hosts below
    if auto_add_host_key:
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    else:
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
    try:
        client.connect(
            node.lan_ip,
            username=user,
            password=password,
            timeout=10,
            banner_timeout=10,
            auth_timeout=10,
            look_for_keys=False,
            allow_agent=False,
        )
        _stdin, stdout, stderr = client.exec_command(
            "hostname; echo ---IFCONFIG---; ifconfig", timeout=30
        )
        out_bytes, err_bytes = read_channels(
            stdout, stderr, channel=getattr(stdout, "channel", None)
        )
        output = out_bytes.decode(errors="replace")
        err_text = err_bytes.decode(errors="replace").strip()
    except Exception as exc:  # noqa: BLE001 - reported as a FAIL line below
        return False, [f"SSH to {node.lan_ip} failed: {exc}"]
    finally:
        client.close()

    ok = True
    if err_text:
        details.append(f"stderr: {err_text}")
    head, _, ifconfig_text = output.partition("---IFCONFIG---")
    hostname = head.strip().splitlines()[0].strip() if head.strip() else ""
    short_hostname = hostname.split(".")[0]
    if short_hostname == node.name:
        details.append(f"hostname={hostname} (expected {node.name})")
    else:
        ok = False
        details.append(f"hostname={hostname!r} (expected {node.name})")

    expected = {
        "vtnet0": node.wan_ip,
        "vtnet1": node.lan_ip,
        "vtnet2": node.sync_ip,
    }
    interfaces = parse_ifconfig_inets(ifconfig_text)
    for iface, ip in expected.items():
        got = interfaces.get(iface, [])
        if ip in got:
            details.append(f"{iface} has {ip}")
        else:
            ok = False
            details.append(
                f"{iface} IPv4={got or 'none'} (expected {ip})"
            )
    return ok, details


def cmd_verify(args: argparse.Namespace) -> int:
    results: list[tuple[str, bool | None, str]] = []  # None = SKIP

    def record(label: str, ok: bool | None, detail: str = "") -> None:
        status = "SKIP" if ok is None else ("PASS" if ok else "FAIL")
        results.append((label, ok, detail))
        suffix = f" -- {detail}" if detail else ""
        print(f"[{status}] {label}{suffix}")

    user = os.environ.get("PFSENSE_USER", "admin")
    password = os.environ.get("PFSENSE_PASSWORD") or None

    for node in NODES:
        state = try_domstate(node.name)
        record(
            f"{node.name} domain running",
            state == "running",
            f"domstate={state or 'undefined'}",
        )

        try:
            bridges = nic_bridges(node.name)
            bridges_ok = bridges == list(EXPECTED_BRIDGES)
            bridges_detail = f"domiflist bridges={bridges} " \
                f"(expected {list(EXPECTED_BRIDGES)} = WAN/LAN/SYNC)"
        except GoldenError as exc:
            bridges_ok, bridges_detail = False, str(exc)
        record(f"{node.name} NIC bridges WAN/LAN/SYNC", bridges_ok, bridges_detail)

        gui_ok, gui_detail = gui_check(
            node.gui_url, timeout=10.0, ca_file=getattr(args, "ca_file", None)
        )
        record(f"{node.name} GUI {node.gui_url}", gui_ok, gui_detail)

        record(f"{node.name} ping {node.lan_ip}", ping(node.lan_ip))

        if password:
            ssh_ok, ssh_details = ssh_check(
                node,
                user,
                password,
                auto_add_host_key=getattr(args, "auto_add_host_key", False),
            )
            record(
                f"{node.name} SSH hostname/interface IPs",
                ssh_ok,
                "; ".join(ssh_details),
            )
        else:
            record(
                f"{node.name} SSH hostname/interface IPs",
                None,
                "skipped: PFSENSE_PASSWORD not set",
            )

    passed = sum(1 for _label, ok, _d in results if ok is True)
    failed = sum(1 for _label, ok, _d in results if ok is False)
    skipped = sum(1 for _label, ok, _d in results if ok is None)
    print(
        f"verify: {passed} PASS, {failed} FAIL, {skipped} SKIP "
        f"({len(results)} checks)"
    )
    if failed:
        print("verify: FAIL")
        return 1
    if skipped and not getattr(args, "allow_skip_ssh", False):
        print(
            "verify: SKIP (SSH checks skipped: PFSENSE_PASSWORD not "
            "set; set it, or pass --allow-skip-ssh to accept an "
            "explicit partial result)"
        )
        return 2
    print("verify: PASS" + (" (partial: SSH skipped, --allow-skip-ssh)" if skipped else ""))
    return 0


# --------------------------------------------------------------------------
# export-configs
# --------------------------------------------------------------------------


def extract_csrf(html: str) -> str | None:
    patterns = [
        r'__csrf_magic["\']?\s*[^>]*?value\s*=\s*["\']([^"\']+)["\']',
        r'value\s*=\s*["\']([^"\']+)["\'][^>]*__csrf_magic',
    ]
    for pattern in patterns:
        match = re.search(pattern, html)
        if match:
            return match.group(1)
    return None


def fetch_config(
    node: Node,
    user: str,
    password: str,
    *,
    ca_file: Path | str | None = None,
) -> bytes:
    """Download config.xml from one GUI (adapted pfdownload.py flow)."""
    try:
        import requests
    except ImportError as exc:  # pragma: no cover - depends on host packages
        raise GoldenError(
            "the `requests` package is required for export-configs; "
            "install it (`sudo apt install python3-requests` or "
            "`/usr/bin/python3 -m pip install --user requests`)"
        ) from exc

    base = f"https://{node.lan_ip}"
    session = requests.Session()
    # Resolve TLS verification before any privileged request:
    # explicit --ca-file wins; otherwise a validated
    # REQUESTS_CA_BUNDLE/CURL_CA_BUNDLE environment bundle is used
    # (an invalid one raises here, never silently ignored); only
    # when neither is present does this stay explicitly False.
    # Pass the selected bundle on every request as well as on the
    # session: per-request verify wins over the environment while
    # proxy/netrc handling is preserved.
    ca_verify = resolve_ca_verify(ca_file)
    session.verify = ca_verify
    if ca_verify is False:
        # Lab GUIs use self-signed certificates: unverified, loudly.
        warn_unverified_tls()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            response = session.get(
                f"{base}/index.php", timeout=15, verify=ca_verify
            )
            response.raise_for_status()
            csrf = extract_csrf(response.text)
            if not csrf:
                raise GoldenError(
                    f"{node.name}: login page at {base}/index.php has no "
                    "__csrf_magic token (GUI changed or not pfSense?)"
                )
            login_response = session.post(
                f"{base}/index.php",
                data={
                    "usernamefld": user,
                    "passwordfld": password,
                    "__csrf_magic": csrf,
                    "login": "Login",
                },
                timeout=15,
                verify=ca_verify,
            )
            login_response.raise_for_status()
            backup_page = session.get(
                f"{base}/diag_backup.php", timeout=15, verify=ca_verify
            )
            backup_page.raise_for_status()
            if "usernamefld" in backup_page.text:
                raise GoldenError(
                    f"{node.name}: login failed (still on the login form "
                    f"at {base}); check PFSENSE_USER/PFSENSE_PASSWORD"
                )
            csrf = extract_csrf(backup_page.text)
            if not csrf:
                raise GoldenError(
                    f"{node.name}: {base}/diag_backup.php has no "
                    "__csrf_magic token after login"
                )
            download = session.post(
                f"{base}/diag_backup.php",
                data={
                    "__csrf_magic": csrf,
                    "download": "Download configuration as XML",
                    "backuparea": "",
                    "restorearea": "",
                    "conffile": "",
                },
                timeout=30,
                verify=ca_verify,
            )
    except GoldenError:
        raise
    except Exception as exc:  # noqa: BLE001 - re-raised as user-facing error
        raise GoldenError(f"{node.name}: config download from {base} failed: {exc}") from exc

    if download.status_code != 200 or not download.content:
        raise GoldenError(
            f"{node.name}: download returned HTTP {download.status_code} "
            f"with {len(download.content)} bytes from {base}/diag_backup.php"
        )
    return download.content


def is_inside_git_worktree(path: Path) -> bool:
    for parent in (path, *path.parents):
        if (parent / ".git").exists():
            return True
    return False


def prepare_backup_dir(dest: Path) -> None:
    if dest.exists():
        if not dest.is_dir():
            raise GoldenError(f"backup destination {dest} exists and is not a directory")
        if any(dest.iterdir()):
            raise GoldenError(
                f"backup destination {dest} already exists and is not empty; "
                "choose another --backup-dir"
            )
    else:
        dest.mkdir(parents=True, mode=0o700)
    dest.chmod(0o700)


def write_private(path: Path, data: bytes) -> None:
    """Atomically write ``data`` to ``path`` with mode 0600.

    Writes a 0600 temp file in the same directory (``fchmod`` before
    writing, partial-write loop), fsyncs it, then ``os.replace``s it
    over the destination — so a pre-existing file never sits in a
    wider mode mid-write, partial writes cannot truncate silently,
    and a crash never leaves a half-written config at ``path``.
    """
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp"
    )
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, 0o600)
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            if written == 0:
                raise OSError(f"short write to {tmp_path}")
            view = view[written:]
        os.fsync(fd)
        os.close(fd)
        fd = -1
        os.replace(tmp_path, path)
        path.chmod(0o600)
    finally:
        if fd >= 0:
            os.close(fd)
        if tmp_path.exists():
            tmp_path.unlink()


def cmd_export_configs(args: argparse.Namespace) -> int:
    user = os.environ.get("PFSENSE_USER", "admin")
    password = os.environ.get("PFSENSE_PASSWORD")
    if not password:
        raise GoldenError(
            "PFSENSE_PASSWORD is not set; export-configs needs it to log "
            "in to both GUIs. Set it in the environment (never as a CLI "
            "argument, never in git)."
        )

    # Resolve and validate the destination first, so a refused backup
    # directory never triggers a GUI login.
    if getattr(args, "backup_dir", None):
        dest = Path(args.backup_dir).expanduser().resolve()
    else:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        dest = (default_backup_base() / stamp).resolve()

    if is_inside_git_worktree(dest) and os.environ.get(ALLOW_IN_REPO_ENV) != "1":
        raise GoldenError(
            f"refusing to write config.xml backups inside a git working "
            f"tree: {dest}. Backups default to {default_backup_base()} "
            f"(<UTC timestamp>/, mode 0700, files 0600). To override "
            f"knowingly, set {ALLOW_IN_REPO_ENV}=1."
        )

    # Download and validate both configs before touching the filesystem.
    fetched: list[dict[str, object]] = []
    for node in NODES:
        print(f"  {node.name}: downloading config from {node.gui_url} ...")
        content = fetch_config(
            node, user, password, ca_file=getattr(args, "ca_file", None)
        )
        try:
            root = ET.fromstring(content)
        except ET.ParseError as exc:
            raise GoldenError(
                f"{node.name}: downloaded data is not valid XML: {exc}"
            ) from exc
        if root.tag != "pfsense":
            raise GoldenError(
                f"{node.name}: downloaded XML root is <{root.tag}>, "
                "expected <pfsense>"
            )
        fetched.append(
            {
                "node": node,
                "file": f"{node.name}-config.xml",
                "content": content,
                "sha256": hashlib.sha256(content).hexdigest(),
                "hostname": root.findtext("./system/hostname"),
            }
        )

    prepare_backup_dir(dest)
    manifest_nodes = []
    sha_lines = []
    for item in fetched:
        node = item["node"]
        assert isinstance(node, Node)
        assert isinstance(item["content"], bytes)
        target = dest / str(item["file"])
        write_private(target, item["content"])
        sha_lines.append(f"{item['sha256']}  {item['file']}")
        manifest_nodes.append(
            {
                "node": node.name,
                "domain": node.name,
                "source_url": node.gui_url,
                "file": item["file"],
                "size_bytes": len(item["content"]),
                "sha256": item["sha256"],
                "hostname_in_config": item["hostname"],
            }
        )
        print(f"  {node.name}: {item['file']} sha256={item['sha256']}")

    manifest = {
        "tool": "infra/kvm/golden/golden.py export-configs",
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "nodes": manifest_nodes,
    }
    write_private(dest / "SHA256SUMS", ("\n".join(sha_lines) + "\n").encode())
    write_private(
        dest / "manifest.json",
        (json.dumps(manifest, indent=2) + "\n").encode(),
    )

    print(f"export-configs: OK, backup directory {dest} (mode 0700)")
    print("Record these hashes in the build log (never the config.xml):")
    for line in sha_lines:
        print(f"  {line}")
    return 0


# --------------------------------------------------------------------------
# snapshot
# --------------------------------------------------------------------------


def shutdown_gracefully(domain: str, timeout: int) -> None:
    state = domstate(domain)
    if state == "shut off":
        print(f"  {domain}: already shut off")
        return
    if state != "running":
        raise GoldenError(
            f"{domain} is in unexpected state '{state}'; resolve it "
            "manually before snapshotting (golden.py will not force it off)"
        )
    print(f"  {domain}: gracefully shutting down (virsh shutdown)...")
    result = virsh("shutdown", domain)
    if result.returncode != 0:
        raise GoldenError(
            f"`virsh shutdown {domain}` failed: "
            f"{(result.stderr or result.stdout).strip()}"
        )
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if try_domstate(domain) == "shut off":
            print(f"  {domain}: shut off")
            return
        time.sleep(5.0)
    raise GoldenError(
        f"{domain} did not shut off within {timeout}s after "
        "`virsh shutdown`; refusing to force it off. Check the guest "
        "console, then re-run snapshot."
    )


def cmd_snapshot(args: argparse.Namespace) -> int:
    # Validate domains up front.
    for node in NODES:
        domstate(node.name)

    existing = {node.name: set(snapshot_names(node.name)) for node in NODES}
    to_create = [
        (dom, name, desc)
        for dom, name, desc in SNAPSHOT_PLAN
        if name not in existing[dom]
    ]
    skipped = [(dom, name) for dom, name, _desc in SNAPSHOT_PLAN
               if name in existing[dom]]
    for dom, name in skipped:
        print(f"  {dom}: snapshot '{name}' already exists, skipping")

    if not to_create:
        print("snapshot: OK (all golden snapshots already exist; nothing done)")
        _print_snapshot_lists()
        return 0

    print("== snapshot: graceful shutdown before disk-only snapshot creation ==")
    for node in NODES:
        shutdown_gracefully(node.name, args.timeout)

    failures: list[str] = []
    for dom, name, desc in to_create:
        print(f"  {dom}: creating snapshot '{name}'...")
        result = virsh("snapshot-create-as", dom, name, desc)
        if result.returncode != 0:
            failures.append(
                f"{dom}/{name}: {(result.stderr or result.stdout).strip()}"
            )
            print(f"  {dom}: snapshot '{name}' FAILED")
        else:
            print(f"  {dom}: snapshot '{name}' created")

    _print_snapshot_lists()
    print(
        "snapshot: VMs are left shut off (deterministic end state). "
        "Run `golden.py start` when you need them again."
    )
    if failures:
        print("snapshot: FAIL")
        for failure in failures:
            print(f"  - {failure}")
        return 1
    print("snapshot: OK")
    return 0


def _print_snapshot_lists() -> None:
    for node in NODES:
        print(f"  snapshots on {node.name}:")
        result = virsh("snapshot-list", node.name)
        output = (result.stdout or result.stderr).strip()
        for line in output.splitlines() or ["  (none)"]:
            print(f"    {line}")


# --------------------------------------------------------------------------
# status
# --------------------------------------------------------------------------


def cmd_status(args: argparse.Namespace) -> int:
    # Read-only, but not silently green: missing links, undefined
    # domains, NIC/snapshot errors, or a *running* VM whose GUI is
    # unreachable make the summary PARTIAL with exit 1. (A shut-off
    # VM's GUI being unreachable is the expected golden end-state and
    # is labelled as such, not counted as a problem.)
    problems: list[str] = []
    print("== host links ==")
    for link in REQUIRED_HOST_LINKS:
        present = host_link_exists(link)
        state = "present" if present else "MISSING"
        print(f"  {link}: {state}")
        if not present:
            problems.append(f"host link {link} missing")

    for node in NODES:
        print(f"== {node.name} ==")
        state = try_domstate(node.name)
        if state is None:
            problems.append(f"{node.name} domain undefined")
            print(f"  domstate: undefined on {VIRSH_URI}")
            continue
        print(f"  domstate: {state}")
        try:
            print(f"  NIC bridges (WAN/LAN/SYNC): {nic_bridges(node.name)}")
        except GoldenError as exc:
            problems.append(f"{node.name} NIC bridges error: {exc}")
            print(f"  NIC bridges: error: {exc}")
        try:
            names = snapshot_names(node.name)
            print(f"  snapshots: {names or '(none)'}")
        except GoldenError as exc:
            problems.append(f"{node.name} snapshots error: {exc}")
            print(f"  snapshots: error: {exc}")
        gui_ok, gui_detail = gui_check(
            node.gui_url, timeout=5.0, ca_file=getattr(args, "ca_file", None)
        )
        if gui_ok:
            print(f"  GUI {node.gui_url}: {gui_detail} (HTTP 200)")
        elif state == "running":
            problems.append(f"{node.name} GUI unreachable while running ({gui_detail})")
            print(f"  GUI {node.gui_url}: {gui_detail} (UNREACHABLE while running)")
        else:
            print(
                f"  GUI {node.gui_url}: {gui_detail} "
                f"(unreachable, VM {state} — expected when shut off)"
            )

    if problems:
        print(
            "status: PARTIAL ("
            + "; ".join(problems)
            + "; use `verify` for strict checks)"
        )
        return 1
    print("status: OK (informational; use `verify` for strict checks)")
    return 0


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="golden.py",
        description=(
            "M1 golden-state automation for the pfSense HA lab: "
            "start -> verify -> export-configs -> snapshot. "
            f"All libvirt operations use `virsh -c {VIRSH_URI}`."
        ),
    )
    # Top-level --ca-file (before the subcommand) plus a SUPPRESS-default
    # copy on each TLS-using subcommand, so both
    # `golden.py --ca-file CA verify` and `golden.py verify --ca-file CA`
    # work. Without it, a validated REQUESTS_CA_BUNDLE/CURL_CA_BUNDLE
    # environment bundle is used; only with neither is GUI TLS
    # unverified (loud warning).
    parser.add_argument(
        "--ca-file",
        type=Path,
        default=None,
        help=(
            "CA bundle file or CA directory to verify the "
            "(self-signed) GUI certificates against (wins over "
            "REQUESTS_CA_BUNDLE/CURL_CA_BUNDLE; without either TLS "
            "is unverified, loud warning)"
        ),
    )

    def add_ca_file(subparser: argparse.ArgumentParser) -> None:
        subparser.add_argument(
            "--ca-file",
            type=Path,
            default=argparse.SUPPRESS,
            help=(
                "CA bundle file or CA directory to verify GUI TLS "
                "against (see top-level --ca-file)"
            ),
        )

    subparsers = parser.add_subparsers(dest="command", required=True)

    p_start = subparsers.add_parser(
        "start",
        help="check bridges/shims, start fw1/fw2 if shut off, wait for GUIs",
    )
    p_start.add_argument(
        "--timeout",
        type=positive_int,
        default=180,
        help="seconds to wait for both GUIs to answer HTTP 200 (default: 180)",
    )
    add_ca_file(p_start)
    p_start.set_defaults(func=cmd_start)

    p_verify = subparsers.add_parser(
        "verify",
        help="strict checks (domains, GUI, ping, NIC order, optional SSH)",
    )
    p_verify.add_argument(
        "--allow-skip-ssh",
        action="store_true",
        help=(
            "accept skipped SSH checks (no PFSENSE_PASSWORD) as a "
            "partial PASS; without it skipped SSH exits 2"
        ),
    )
    p_verify.add_argument(
        "--auto-add-host-key",
        action="store_true",
        help=(
            "accept and record unknown SSH host keys (explicit lab "
            "TOFU); default verifies against ~/.ssh/known_hosts "
            "(RejectPolicy — seed it with ssh-keyscan first)"
        ),
    )
    add_ca_file(p_verify)
    p_verify.set_defaults(func=cmd_verify)

    p_export = subparsers.add_parser(
        "export-configs",
        help="download config.xml from both GUIs into a private backup dir",
    )
    p_export.add_argument(
        "--backup-dir",
        default=None,
        help=(
            "backup directory (files 0600, dir 0700); default: "
            "$XDG_DATA_HOME/pfsense-ha-lab/backups/<UTC timestamp>/ "
            "(~/.local/share/pfsense-ha-lab/backups/<UTC timestamp>/)."
            " Refused inside a git working tree unless "
            f"{ALLOW_IN_REPO_ENV}=1"
        ),
    )
    add_ca_file(p_export)
    p_export.set_defaults(func=cmd_export_configs)

    p_snapshot = subparsers.add_parser(
        "snapshot",
        help=(
            "create golden snapshots fw1-clean/fw2-clean/fw-clean "
            "(graceful shutdown first; VMs left shut off)"
        ),
    )
    p_snapshot.add_argument(
        "--timeout",
        type=positive_int,
        default=120,
        help="seconds to wait for graceful shutdown (default: 120)",
    )
    p_snapshot.set_defaults(func=cmd_snapshot)

    p_status = subparsers.add_parser(
        "status",
        help="read-only summary (informational, unlike strict verify)",
    )
    add_ca_file(p_status)
    p_status.set_defaults(func=cmd_status)

    return parser


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(line_buffering=True)
    args = build_parser().parse_args(argv)
    # snapshot has no subparser --ca-file; ensure the attribute exists.
    if not hasattr(args, "ca_file"):
        args.ca_file = None
    try:
        if args.ca_file is not None and not (
            Path(args.ca_file).is_file() or Path(args.ca_file).is_dir()
        ):
            raise GoldenError(f"--ca-file not found: {args.ca_file}")
        return args.func(args)
    except GoldenError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:  # pragma: no cover
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
