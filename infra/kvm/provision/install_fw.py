#!/usr/bin/python3
"""Unattended pfSense install driver over the libvirt serial console.

Reconstructed from the Dec 14-15 install helper that lived in /tmp and
was lost on reboot. The recovered helper:

1. (re)defined the fw1/fw2 libvirt domain from ``infra/kvm/domain-<node>.xml``
   and started it,
2. attached to ``virsh console`` with pexpect and answered the serial
   installer's ``Console type`` prompt with ``xterm``,
3. captured the serial log while polling ``virsh domblkinfo`` allocation
   growth as a rough install-progress signal until a deadline passed.

Success is not assumed: exit 0 only when the prompt was answered, allocation grew past ``--allocation-threshold``, and reboot/progress/EOF evidence followed *after* that threshold. Exit 0 proves only that capture evidence — not that the guest booted; do a fresh-boot check (GUI/verify). Prompt timeout, EOF/no-growth, capture errors, or install-timeout without that evidence return non-zero.

Examples:
    python3 install_fw.py fw1 --force
    python3 install_fw.py fw2 --reuse-domain
"""

import argparse
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
STATE_DIR = Path(
    os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")
) / "pfsense-ha-lab"
REBOOT_RE = re.compile(r"\b(reboot|rebooting|restarting)\b", re.IGNORECASE)
PROGRESS_RE = re.compile(r"(welcome to pfsense|pfsense console|login:|freebsd.*(?:boot|loader))", re.IGNORECASE)


def allocation_grew(initial: int | None, maximum: int | None, threshold: int) -> bool:
    """True if max crossed threshold and grew, or already past it at first poll (--reuse-domain)."""
    return maximum is not None and maximum > threshold and (initial is None or maximum > initial or initial > threshold)


def install_succeeded(*, prompt_seen, initial_allocation, max_allocation, allocation_threshold, reboot_seen, progress_after_threshold, eof_after_threshold, capture_error=False) -> bool:
    """Capture predicate: prompt + allocation growth + post-threshold evidence; error is never success."""
    return not capture_error and prompt_seen and allocation_grew(initial_allocation, max_allocation, allocation_threshold) and (reboot_seen or progress_after_threshold or eof_after_threshold)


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
        if state != "shut off" and not args.force:
            print(
                f"error: domain '{name}' is '{state}' (not shut off); pass --force to "
                "destroy it before reinstalling, or use --reuse-domain",
                file=sys.stderr,
            )
            return 1
        if state != "shut off":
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
    """Capture the install; 0 only on install_succeeded() (see module docstring)."""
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
    log_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    console_cmd = virsh_command(
        ["console", args.node], args.uri, args.use_sg
    )
    # Text mode: bytes mode drops re.IGNORECASE from str patterns (see README).
    child = pexpect.spawn(
        console_cmd[0], console_cmd[1:], timeout=15, encoding="utf-8", codec_errors="replace"
    )
    prompt_seen = reboot_seen = progress_after_threshold = eof_after_threshold = capture_error = False
    initial_allocation = max_allocation = None
    log_fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(log_fd, "w", encoding="utf-8", errors="replace") as log_file:
        child.logfile = log_file
        try:
            child.expect(
                "Console type", timeout=args.console_prompt_timeout
            )
            prompt_seen = True
            print("console-type prompt -> xterm", flush=True)
            child.sendline("xterm")
        except Exception as exc:  # pexpect.TIMEOUT / EOF: never success
            print(f"error: console-type prompt not seen: {exc}", file=sys.stderr, flush=True)
            child.close(force=True)
            print(f"serial log: {log_path}")
            return 1
        patterns = [pexpect.TIMEOUT, pexpect.EOF, REBOOT_RE, PROGRESS_RE]
        deadline = time.monotonic() + args.install_timeout
        while time.monotonic() < deadline:
            try:
                index = child.expect(patterns, timeout=args.poll_interval)
            except Exception as exc:  # EOF/TIMEOUT are patterns; this is unexpected
                print(f"error: console capture failed: {exc}", file=sys.stderr, flush=True)
                capture_error = True
                break
            evidence, over = f"{child.before or ''}{child.after or ''}", max_allocation is not None and max_allocation > args.allocation_threshold
            if index == 1:  # EOF: evidence only if allocation already crossed
                eof_after_threshold = over
                break
            if index == 2 and over and REBOOT_RE.search(evidence):
                reboot_seen = True
            elif index == 3 and over and PROGRESS_RE.search(evidence):
                progress_after_threshold = True
            if index != 0:
                continue
            result = run_virsh(
                ["domblkinfo", args.node, args.disk_device],
                args.uri,
                args.use_sg,
            )
            allocation = parse_allocation(result.stdout) if result.returncode == 0 else None
            print(f"alloc={allocation}", flush=True)
            if allocation is not None:
                initial_allocation = allocation if initial_allocation is None else initial_allocation
                max_allocation = allocation if max_allocation is None else max(max_allocation, allocation)
                if allocation > args.allocation_threshold:
                    print(
                        "install data present; continuing capture for reboot",
                        flush=True,
                    )
    child.close(force=True)
    print(f"install capture ended: prompt_seen={prompt_seen} initial={initial_allocation} max={max_allocation} reboot={reboot_seen} progress={progress_after_threshold} eof={eof_after_threshold} capture_error={capture_error}")
    print(f"serial log: {log_path}")
    if install_succeeded(prompt_seen=prompt_seen, initial_allocation=initial_allocation, max_allocation=max_allocation, allocation_threshold=args.allocation_threshold, reboot_seen=reboot_seen, progress_after_threshold=progress_after_threshold, eof_after_threshold=eof_after_threshold, capture_error=capture_error):
        print("install capture done (does NOT prove guest booted — verify fresh boot separately)")
        return 0
    print("error: install capture incomplete (prompt + allocation growth + post-threshold reboot/progress/EOF required)", file=sys.stderr)
    return 1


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
