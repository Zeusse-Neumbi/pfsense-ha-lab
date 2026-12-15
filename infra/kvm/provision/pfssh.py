#!/usr/bin/python3
"""Run one command on a pfSense node over SSH (paramiko).

Reconstructed from the Dec 15 helper that lived in /tmp and was lost on
reboot. The recovered helper connected as ``admin`` with a hardcoded
password (now ``PFSENSE_USER`` / ``PFSENSE_PASSWORD`` or a getpass
prompt), ran a single remote command, and printed stdout/stderr. Its
command timeout was raised in-session from 30 s to 600 s for slow
``pkg install`` runs; that 600 s default is preserved here.

Host-key handling is stricter than the recovered AutoAddPolicy: by
default paramiko verifies the host against ``~/.ssh/known_hosts``
(populate it with ``ssh-keyscan``, or log in once with OpenSSH). Pass
--auto-add-host-key to accept-and-record a new lab host key (TOFU) —
the old behaviour, now explicit.

Examples:
    export PFSENSE_PASSWORD='...'
    /usr/bin/python3 pfssh.py 10.10.20.252 "ifconfig | grep -E '^[a-z]+[0-9]:|inet '"
    /usr/bin/python3 pfssh.py 10.10.20.252 ping -c2 -W2 172.16.20.2
    /usr/bin/python3 pfssh.py --auto-add-host-key 10.10.20.253 "ping -c2 -W2 172.16.20.1"

First connect (host key not in ~/.ssh/known_hosts yet): either seed it
with ``ssh-keyscan -H 10.10.20.252 >> ~/.ssh/known_hosts`` (and .253),
log in once with OpenSSH, or pass the explicit ``--auto-add-host-key``
TOFU flag for that first lab contact. Without one of those the default
RejectPolicy fails loudly instead of silently trusting a new key.

Note: ``pkg install -y pfSense-pkg-sudo`` was attempted through this
helper in the original session. It needs working DNS/Internet via the
WAN path, which is still unresolved (#13, sudo package #14) — see
README.en.md in this directory.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
import threading
from pathlib import Path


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
    """Drain stdout and stderr concurrently, then allow exit-status read.

    Reading stdout to EOF before touching stderr deadlocks when the
    remote command fills the stderr pipe buffer (and vice versa).

    If either reader fails (e.g. the stdout reader hits the command
    timeout while the remote keeps writing to stderr), the shared
    channel is closed so the other reader unblocks instead of the
    join waiting forever; both readers are then joined and the first
    failure is re-raised to the caller. The same closing happens
    when Ctrl-C (``KeyboardInterrupt``) interrupts a join: the
    channel is closed, both readers are joined, and the interrupt
    is re-raised so the caller's ``finally`` can close the client
    instead of non-daemon readers keeping the process alive.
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
                # Keep joining (the channel close above unblocks the
                # readers); re-raise the first interrupt afterwards.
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
    makes ``--auto-add-host-key`` work on a host with no known_hosts
    yet. Callers swallow OSError so the connect below fails loudly.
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


def resolve_password(parser: argparse.ArgumentParser) -> str:
    """Return PFSENSE_PASSWORD, prompt via getpass, or fail (exit 2)."""
    password = os.environ.get("PFSENSE_PASSWORD")
    if password:
        return password
    if sys.stdin.isatty():
        return getpass.getpass("pfSense password: ")
    parser.error(
        "PFSENSE_PASSWORD is not set and stdin is not a TTY; "
        "set it in the environment (never commit it)"
    )
    raise AssertionError("parser.error must exit")  # pragma: no cover


def import_paramiko():
    """Import paramiko lazily so --help works without it installed."""
    try:
        import paramiko
    except ImportError:
        print(
            "error: python3-paramiko is required "
            "(sudo apt install python3-paramiko, or pip install paramiko)",
            file=sys.stderr,
        )
        raise SystemExit(1) from None
    return paramiko


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run one command on a pfSense host over SSH using "
            "PFSENSE_USER / PFSENSE_PASSWORD; the remote exit status "
            "becomes this script's exit status."
        ),
        epilog=(
            "Remote commands run in the pfSense admin shell. Quote "
            "shell metacharacters (;, |, ...) or pass words unquoted "
            "and they are joined with spaces."
        ),
    )
    parser.add_argument(
        "host",
        help="pfSense host, e.g. FW1 LAN 10.10.20.252 or FW2 10.10.20.253",
    )
    parser.add_argument(
        "command",
        nargs="+",
        help="remote command (words are joined with spaces)",
    )
    parser.add_argument(
        "--username",
        default=os.environ.get("PFSENSE_USER", "admin"),
        help="SSH user (default: $PFSENSE_USER or 'admin')",
    )
    parser.add_argument(
        "--port",
        type=positive_int,
        default=22,
        help="SSH port (default: %(default)s)",
    )
    parser.add_argument(
        "--timeout",
        type=positive_int,
        default=15,
        help="connection timeout in seconds (default: %(default)s)",
    )
    parser.add_argument(
        "--command-timeout",
        type=positive_int,
        default=600,
        help=(
            "remote command timeout in seconds (default: %(default)s; "
            "raised for slow pkg operations)"
        ),
    )
    parser.add_argument(
        "--auto-add-host-key",
        action="store_true",
        help=(
            "accept and record unknown host keys (lab TOFU, the "
            "original AutoAddPolicy behaviour); default verifies "
            "against ~/.ssh/known_hosts"
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    command = " ".join(args.command)
    password = resolve_password(parser)
    paramiko = import_paramiko()

    client = paramiko.SSHClient()
    client.load_system_host_keys()
    known_hosts = Path(os.path.expanduser("~/.ssh/known_hosts"))
    if args.auto_add_host_key:
        try:
            prepare_tofu_known_hosts(known_hosts)
        except OSError:
            pass  # the connect below fails loudly instead
    try:
        client.load_host_keys(str(known_hosts))
    except OSError:
        pass  # verification will fail loudly for unknown hosts below
    if args.auto_add_host_key:
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    else:
        client.set_missing_host_key_policy(paramiko.RejectPolicy())

    # ``finally`` closes the client on every path — including
    # KeyboardInterrupt (Ctrl-C) during the reader joins, which
    # ``except Exception`` would otherwise bypass, leaving the
    # non-daemon reader threads (and the connection) hanging.
    try:
        try:
            client.connect(
                args.host,
                port=args.port,
                username=args.username,
                password=password,
                timeout=args.timeout,
                look_for_keys=False,
                allow_agent=False,
            )
        except Exception as exc:
            print(f"SSH CONNECT FAIL {args.host} {exc}", file=sys.stderr)
            return 1

        try:
            _stdin, stdout, stderr = client.exec_command(
                command, timeout=args.command_timeout
            )
            out_bytes, err_bytes = read_channels(
                stdout, stderr, channel=getattr(stdout, "channel", None)
            )
            out_text = out_bytes.decode(errors="replace")
            err_text = err_bytes.decode(errors="replace")
            status = stdout.channel.recv_exit_status()
        except Exception as exc:
            print(f"SSH COMMAND FAIL {args.host}: {exc}", file=sys.stderr)
            return 1
        if out_text:
            print(out_text, end="" if out_text.endswith("\n") else "\n")
        if err_text.strip():
            print("STDERR:", err_text)
        return status
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
