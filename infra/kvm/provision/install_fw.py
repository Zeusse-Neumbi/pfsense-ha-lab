#!/usr/bin/env python3
"""Unattended pfSense install driver over the libvirt serial console.

Reconstructed from the Dec 14-15 install helper that lived in /tmp and
was lost on reboot. The recovered helper:

1. (re)defined the fw1/fw2 libvirt domain from ``infra/kvm/domain-<node>.xml``
   and started it,
2. attached to ``virsh console`` with pexpect and answered the serial
   installer's ``Console type`` prompt with ``xterm``,
3. captured the serial log while polling ``virsh domblkinfo`` allocation
   growth as a rough install-progress signal until a deadline passed.

This version keeps that behaviour (including the final ``vda`` disk-device
name from the bus-0 virtio templates) but adds argparse, timeouts, exit
codes, a non-destructive default for running domains, and a log location
outside the repository. It needs no pfSense password: it only drives the
installer on the serial console.

Examples:
    python3 install_fw.py fw1 --force
    python3 install_fw.py fw2 --reuse-domain
"""

import argparse
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
STATE_DIR = Path(
    os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")
) / "pfsense-ha-lab"


def virsh_command(args: list[str], uri: str, use_sg: bool) -> list[str]:
    """Build the virsh invocation, optionally through ``sg libvirt``."""
    virsh_args = ["virsh", "-c", uri, *args]
    if use_sg:
        return ["sg", "libvirt", "-c", shlex.join(virsh_args)]
    return virsh_args


def run_virsh(
    args: list[str], uri: str, use_sg: bool
) -> subprocess.CompletedProcess[str]:
    """Run virsh, mirroring its output, and return the completed process."""
    result = subprocess.run(
        virsh_command(args, uri, use_sg),
        capture_output=True,
        text=True,
        check=False,
    )
    if result.stdout.strip():
        print(result.stdout.strip(), flush=True)
    if result.stderr.strip():
        print(result.stderr.strip(), flush=True)
    return result


def domain_state(name: str, uri: str, use_sg: bool) -> str | None:
    """Return the domain state (e.g. 'running', 'shut off') or None."""
    result = run_virsh(["domstate", name], uri, use_sg)
    if result.returncode != 0:
        return None
    return result.stdout.strip().lower() or None


def prepare_domain(args: argparse.Namespace) -> int:
    """Destroy/undefine/define/start the domain unless --reuse-domain."""
    name = args.node
    if args.reuse_domain:
        state = domain_state(name, args.uri, args.use_sg)
        if state is None:
            print(f"error: domain '{name}' is not defined", file=sys.stderr)
            return 1
        if state != "running":
            result = run_virsh(["start", name], args.uri, args.use_sg)
            if result.returncode != 0:
                return 1
        return 0

    state = domain_state(name, args.uri, args.use_sg)
    if state is not None:
        if state == "running" and not args.force:
            print(
                f"error: domain '{name}' is running; pass --force to "
                "destroy it before reinstalling, or use --reuse-domain",
                file=sys.stderr,
            )
            return 1
        if state == "running":
            run_virsh(["destroy", name], args.uri, args.use_sg)
        run_virsh(["undefine", name], args.uri, args.use_sg)

    result = run_virsh(
        ["define", str(args.domain_xml)], args.uri, args.use_sg
    )
    if result.returncode != 0:
        return 1
    result = run_virsh(["start", name], args.uri, args.use_sg)
    if result.returncode != 0:
        return 1
    return 0


def parse_allocation(output: str) -> int | None:
    """Extract the Allocation value (bytes) from domblkinfo output."""
    for line in output.splitlines():
        if "Allocation:" in line:
            try:
                return int(line.split(":", 1)[1].strip())
            except ValueError:
                return None
    return None


def capture_install(args: argparse.Namespace) -> int:
    """Attach to the serial console and capture the unattended install."""
    try:
        import pexpect
    except ImportError:
        print(
            "error: python3-pexpect is required "
            "(sudo apt install python3-pexpect, or pip install pexpect)",
            file=sys.stderr,
        )
        return 1
    log_path = args.log_file
    log_path.parent.mkdir(parents=True, exist_ok=True)
    console_cmd = virsh_command(
        ["console", args.node], args.uri, args.use_sg
    )
    # pexpect.spawn wants the program and an argv list without the program.
    child = pexpect.spawn(
        console_cmd[0], console_cmd[1:], timeout=15
    )
    with open(log_path, "wb") as log_file:
        child.logfile = log_file
        try:
            child.expect(
                "Console type", timeout=args.console_prompt_timeout
            )
            print("console-type prompt -> xterm", flush=True)
            child.sendline("xterm")
        except Exception as exc:  # pexpect.TIMEOUT / EOF
            print(f"console-type wait failed: {exc}", flush=True)

        deadline = time.time() + args.install_timeout
        while time.time() < deadline:
            try:
                child.expect(pexpect.TIMEOUT, timeout=args.poll_interval)
            except Exception as exc:  # EOF or a closed console ends capture
                print(f"expect ended: {exc}", flush=True)
                break
            result = run_virsh(
                ["domblkinfo", args.node, args.disk_device],
                args.uri,
                args.use_sg,
            )
            allocation = parse_allocation(result.stdout)
            print(f"alloc={allocation}", flush=True)
            if allocation is not None and allocation > args.allocation_threshold:
                print(
                    "install data present; continuing capture for reboot",
                    flush=True,
                )
    child.close(force=True)
    print("install capture done")
    print(f"serial log: {log_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Install pfSense unattended: (re)define and start a libvirt "
            "domain and drive its serial-console installer with pexpect."
        ),
        epilog=(
            "Requires: python3-pexpect (or pip install pexpect), virsh, "
            "the unattended ISO at /var/lib/libvirt/images/"
            "pfSense-CE-2.7.2-unattended.iso (see ../build-unattended-iso.sh "
            "and stage-images.sh), and access to qemu:///system (libvirt "
            "group via sg by default). No pfSense password is needed."
        ),
    )
    parser.add_argument(
        "node",
        choices=("fw1", "fw2"),
        help="libvirt domain to install (matches infra/kvm/domain-<node>.xml)",
    )
    parser.add_argument(
        "--domain-xml",
        type=Path,
        default=None,
        help=(
            "domain template to define (default: infra/kvm/domain-<node>.xml "
            "relative to the repository root of this script)"
        ),
    )
    parser.add_argument(
        "--uri",
        default="qemu:///system",
        help="libvirt URI (default: %(default)s)",
    )
    parser.add_argument(
        "--without-sg",
        dest="use_sg",
        action="store_false",
        help=(
            "run virsh directly instead of via `sg libvirt -c`; use when "
            "the current user already has qemu:///system access"
        ),
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="destroy the domain first if it is running (reinstall)",
    )
    parser.add_argument(
        "--reuse-domain",
        action="store_true",
        help=(
            "skip destroy/undefine/define; start the domain if it is shut "
            "off and only capture the serial console"
        ),
    )
    parser.add_argument(
        "--log-file",
        type=Path,
        default=None,
        help=(
            "serial log path (default: "
            "~/.local/share/pfsense-ha-lab/logs/<node>-install-serial.log)"
        ),
    )
    parser.add_argument(
        "--console-prompt-timeout",
        type=int,
        default=150,
        help="seconds to wait for the 'Console type' prompt (default: %(default)s)",
    )
    parser.add_argument(
        "--install-timeout",
        type=int,
        default=900,
        help="seconds to capture the install (default: %(default)s)",
    )
    parser.add_argument(
        "--poll-interval",
        type=int,
        default=15,
        help="seconds between domblkinfo polls (default: %(default)s)",
    )
    parser.add_argument(
        "--disk-device",
        default="vda",
        help=(
            "domblkinfo target device from the domain XML "
            "(default: %(default)s on the bus-0 virtio templates)"
        ),
    )
    parser.add_argument(
        "--allocation-threshold",
        type=int,
        default=1_500_000_000,
        help=(
            "allocation in bytes above which install data is reported "
            "present (default: %(default)s)"
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.domain_xml is None:
        args.domain_xml = REPO_ROOT / "infra" / "kvm" / f"domain-{args.node}.xml"
    if not args.domain_xml.is_file():
        parser.error(f"domain XML not found: {args.domain_xml}")
    if args.log_file is None:
        args.log_file = (
            STATE_DIR / "logs" / f"{args.node}-install-serial.log"
        )

    if prepare_domain(args) != 0:
        return 1
    return capture_install(args)


if __name__ == "__main__":
    sys.exit(main())
