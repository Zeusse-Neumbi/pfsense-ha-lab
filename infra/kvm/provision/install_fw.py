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

Success is *not* assumed: this version returns 0 only when the
``Console type`` prompt was seen and answered, disk allocation grew
past ``--allocation-threshold``, and console evidence consistent
with the install finishing was observed after the threshold was
crossed (a reboot/restart message, post-install console output, or
a console EOF). That exit 0 means only that the *capture* completed
with that evidence — it does **not** prove the installed guest
booted (allocation growth plus a disconnect/progress line does not
establish a fresh boot). The operator must still make an explicit
fresh-boot check before relying on the node: boot the domain and
confirm the guest answers (GUI HTTP 200 / ``golden.py verify`` /
the ``pfdownload.py`` export in the documented flow). A
prompt/console timeout, EOF before the threshold, no allocation
growth, an unexpected console-capture error, or reaching
``--install-timeout`` without that console evidence returns
non-zero. It keeps argparse, timeouts on every virsh subprocess,
checked destroy/undefine exit codes, a non-destructive default for
non-shut-off domains, and a log location outside the repository.
It needs no pfSense password: it only drives the installer on the
serial console.

Examples:
    /usr/bin/python3 install_fw.py fw1 --force
    /usr/bin/python3 install_fw.py fw2 --reuse-domain
"""

from __future__ import annotations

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

# Serial-console capture evidence consistent with the installer
# finishing (not, by itself, proof the installed guest booted).
REBOOT_RE = re.compile(r"\b(reboot|rebooting|restarting)\b", re.IGNORECASE)
PROGRESS_RE = re.compile(
    r"(welcome to pfsense|pfsense console|login:|freebsd.*(?:boot|loader))",
    re.IGNORECASE,
)


def positive_int(value: str) -> int:
    """argparse type: an integer strictly greater than zero."""
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid integer value: {value}") from None
    if number <= 0:
        raise argparse.ArgumentTypeError(f"value must be positive: {value}")
    return number


def non_negative_int(value: str) -> int:
    """argparse type: an integer greater than or equal to zero."""
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid integer value: {value}") from None
    if number < 0:
        raise argparse.ArgumentTypeError(f"value must be non-negative: {value}")
    return number


def allocation_grew(
    initial: int | None, maximum: int | None, threshold: int
) -> bool:
    """True when allocation crossed ``threshold`` with growth evidence.

    Either allocation grew from the first poll to its maximum past the
    threshold, or it was already past the threshold at first poll
    (``--reuse-domain`` joining an install already under way).
    """
    if maximum is None or maximum <= threshold:
        return False
    if initial is None:
        return True
    return maximum > initial or initial > threshold


def install_succeeded(
    *,
    prompt_seen: bool,
    initial_allocation: int | None,
    max_allocation: int | None,
    allocation_threshold: int,
    reboot_seen: bool,
    progress_after_threshold: bool,
    eof_after_threshold: bool,
    capture_error: bool = False,
) -> bool:
    """Single capture-success predicate for :func:`capture_install`.

    True means the console capture completed with the required
    evidence; it does not by itself prove the installed guest
    booted (see the module docstring). An unexpected capture error
    is never success.
    """
    if capture_error:
        return False
    if not prompt_seen:
        return False
    if not allocation_grew(
        initial_allocation, max_allocation, allocation_threshold
    ):
        return False
    return reboot_seen or progress_after_threshold or eof_after_threshold


def virsh_command(args: list[str], uri: str, use_sg: bool) -> list[str]:
    """Build the virsh invocation, optionally through ``sg libvirt``."""
    virsh_args = ["virsh", "-c", uri, *args]
    if use_sg:
        return ["sg", "libvirt", "-c", shlex.join(virsh_args)]
    return virsh_args


def run_virsh(
    args: list[str], uri: str, use_sg: bool, timeout: int = 30
) -> subprocess.CompletedProcess[str]:
    """Run virsh (with a hard timeout), mirroring its output.

    A timeout or exec failure is reported as a completed process with
    ``returncode`` 124/127 so callers' return-code checks fail loudly
    instead of hanging forever or silently continuing.
    """
    if timeout <= 0:
        raise ValueError("virsh timeout must be positive")
    command = virsh_command(args, uri, use_sg)
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        message = f"virsh timed out after {timeout}s: {shlex.join(args)}"
        print(message, file=sys.stderr, flush=True)
        return subprocess.CompletedProcess(command, 124, "", message)
    except OSError as exc:
        message = f"could not run virsh ({command[0]}): {exc}"
        print(message, file=sys.stderr, flush=True)
        return subprocess.CompletedProcess(command, 127, "", message)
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
                f"error: domain '{name}' is '{state}' (not shut off); "
                "pass --force to destroy it before reinstalling, or "
                "use --reuse-domain",
                file=sys.stderr,
            )
            return 1
        if state != "shut off":
            # --force: destroy *any* non-shut-off state (running,
            # paused, crashed, ...), not only "running".
            result = run_virsh(["destroy", name], args.uri, args.use_sg)
            if result.returncode != 0:
                print(
                    f"error: `virsh destroy {name}` failed "
                    f"(exit {result.returncode}); refusing to continue",
                    file=sys.stderr,
                )
                return 1
        result = run_virsh(["undefine", name], args.uri, args.use_sg)
        if result.returncode != 0:
            print(
                f"error: `virsh undefine {name}` failed "
                f"(exit {result.returncode}); refusing to continue",
                file=sys.stderr,
            )
            return 1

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
    """Attach to the serial console and capture the unattended install.

    Returns 0 only on the full capture predicate (see module
    docstring / :func:`install_succeeded`); prompt timeout, EOF
    before install data arrived, no allocation growth, an
    unexpected capture error, or install-timeout without
    reboot/progress/EOF-after-threshold console evidence all
    return 1. Exit 0 does not prove the installed guest booted —
    a separate fresh-boot check (GUI/verify) is still required.
    """
    try:
        import pexpect
    except ImportError:
        print(
            "error: python3-pexpect is required "
            "(sudo apt install python3-pexpect, or pip install pexpect)",
            file=sys.stderr,
        )
        return 1
    for label, value in (
        ("--console-prompt-timeout", args.console_prompt_timeout),
        ("--install-timeout", args.install_timeout),
        ("--poll-interval", args.poll_interval),
    ):
        if value is None or value <= 0:
            print(f"error: {label} must be positive (got {value})", file=sys.stderr)
            return 1
    log_path = args.log_file
    log_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    console_cmd = virsh_command(
        ["console", args.node], args.uri, args.use_sg
    )
    # pexpect.spawn wants the program and an argv list without the program.
    # Text mode (encoding="utf-8") is load-bearing: in pexpect's default
    # bytes mode the compiled str patterns are re-compiled from their
    # .pattern bytes and re.IGNORECASE is silently dropped, so
    # mixed-case console text ("Rebooting", "Welcome to pfSense")
    # would never match REBOOT_RE/PROGRESS_RE.
    child = pexpect.spawn(
        console_cmd[0],
        console_cmd[1:],
        timeout=15,
        encoding="utf-8",
        codec_errors="replace",
    )
    prompt_seen = False
    reboot_seen = False
    progress_after_threshold = False
    eof_after_threshold = False
    capture_error = False
    initial_allocation: int | None = None
    max_allocation: int | None = None
    # Serial log created 0600 from the start. Text mode to match the
    # spawn encoding above (child.before/after/logfile are then str).
    log_fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(log_fd, 0o600)
    except OSError:
        pass
    with os.fdopen(
        log_fd, "w", encoding="utf-8", errors="replace"
    ) as log_file:
        child.logfile = log_file
        try:
            child.expect(
                "Console type", timeout=args.console_prompt_timeout
            )
            prompt_seen = True
            print("console-type prompt -> xterm", flush=True)
            child.sendline("xterm")
        except Exception as exc:  # pexpect.TIMEOUT / EOF
            print(
                f"error: console-type prompt not seen within "
                f"{args.console_prompt_timeout}s: {exc}",
                file=sys.stderr,
                flush=True,
            )
            child.close(force=True)
            print(f"serial log: {log_path}")
            return 1

        patterns = [pexpect.TIMEOUT, pexpect.EOF, REBOOT_RE, PROGRESS_RE]
        deadline = time.monotonic() + args.install_timeout
        while time.monotonic() < deadline:
            try:
                index = child.expect(
                    patterns, timeout=args.poll_interval
                )
            except Exception as exc:
                # EOF/TIMEOUT are expect patterns (indexes 1/0), so an
                # exception reaching here is an unexpected capture
                # error (pty/log failure, ...), never EOF evidence.
                print(
                    f"error: console capture failed: {exc}",
                    file=sys.stderr,
                    flush=True,
                )
                capture_error = True
                break
            before = child.before or ""
            if isinstance(before, bytes):
                before = before.decode(errors="replace")
            after = child.after or ""
            if isinstance(after, bytes):
                after = after.decode(errors="replace")
            elif not isinstance(after, str):
                after = str(after)
            evidence = before + after
            if index == 1:  # EOF: console closed (guest rebooted/off)
                print("serial console EOF", flush=True)
                if (
                    max_allocation is not None
                    and max_allocation > args.allocation_threshold
                ):
                    eof_after_threshold = True
                break
            if index == 2 and REBOOT_RE.search(evidence):
                # Gate on the allocation threshold (as for progress
                # below): an early reboot mention must not combine
                # with later allocation growth into a false success.
                if (
                    max_allocation is not None
                    and max_allocation > args.allocation_threshold
                ):
                    reboot_seen = True
                    print(
                        "reboot progress seen on serial console "
                        "after allocation threshold",
                        flush=True,
                    )
            elif index == 3 and PROGRESS_RE.search(evidence):
                if (
                    max_allocation is not None
                    and max_allocation > args.allocation_threshold
                ):
                    progress_after_threshold = True
                    print(
                        "install progress seen after allocation threshold",
                        flush=True,
                    )
            # Poll disk allocation on every timeout tick.
            if index != 0:
                continue
            result = run_virsh(
                ["domblkinfo", args.node, args.disk_device],
                args.uri,
                args.use_sg,
            )
            allocation = (
                parse_allocation(result.stdout)
                if result.returncode == 0
                else None
            )
            print(f"alloc={allocation}", flush=True)
            if allocation is not None:
                if initial_allocation is None:
                    initial_allocation = allocation
                max_allocation = (
                    allocation
                    if max_allocation is None
                    else max(max_allocation, allocation)
                )
                if allocation > args.allocation_threshold:
                    print(
                        "install data present; continuing capture for reboot",
                        flush=True,
                    )
    child.close(force=True)
    print(
        f"install capture ended: prompt_seen={prompt_seen} "
        f"initial_allocation={initial_allocation} "
        f"max_allocation={max_allocation} "
        f"threshold={args.allocation_threshold} "
        f"reboot_seen={reboot_seen} "
        f"progress_after_threshold={progress_after_threshold} "
        f"eof_after_threshold={eof_after_threshold} "
        f"capture_error={capture_error}"
    )
    print(f"serial log: {log_path}")
    if install_succeeded(
        prompt_seen=prompt_seen,
        initial_allocation=initial_allocation,
        max_allocation=max_allocation,
        allocation_threshold=args.allocation_threshold,
        reboot_seen=reboot_seen,
        progress_after_threshold=progress_after_threshold,
        eof_after_threshold=eof_after_threshold,
        capture_error=capture_error,
    ):
        print(
            "install capture done: console evidence complete "
            "(prompt + allocation growth + reboot/progress/EOF "
            "after threshold). This does NOT prove the installed "
            "guest booted — verify the fresh boot separately "
            "(GUI HTTP 200 / golden.py verify / pfdownload.py) "
            "before relying on this node."
        )
        return 0
    print(
        "error: install capture did not complete with the required "
        "evidence (prompt seen, allocation growth past threshold, "
        "and reboot/progress/EOF-after-threshold console evidence "
        "are all required; timeout, EOF/no-growth, and unexpected "
        "capture errors return non-zero)",
        file=sys.stderr,
    )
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
            "group via sg by default). No pfSense password is needed. "
            "Exit 0 means the serial capture completed with the "
            "required console evidence; it does not by itself prove "
            "the installed guest booted — check the fresh boot "
            "separately (GUI/verify)."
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
        help=(
            "destroy the domain first if it is in any non-'shut off' "
            "state (running/paused/crashed) before reinstalling"
        ),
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
        type=positive_int,
        default=150,
        help="seconds to wait for the 'Console type' prompt (default: %(default)s)",
    )
    parser.add_argument(
        "--install-timeout",
        type=positive_int,
        default=900,
        help="seconds to capture the install (default: %(default)s)",
    )
    parser.add_argument(
        "--poll-interval",
        type=positive_int,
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
        type=non_negative_int,
        default=1_500_000_000,
        help=(
            "allocation in bytes that must be exceeded (with growth "
            "from the first poll) for install data to count as present "
            "(default: %(default)s)"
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
