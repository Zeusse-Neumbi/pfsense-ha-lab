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
the old behaviour, now explicit. For TOFU the missing known_hosts file
is created privately first; otherwise seed it with ssh-keyscan/OpenSSH.

Examples:
    export PFSENSE_PASSWORD='...'
    python3 pfssh.py 10.10.20.252 "ifconfig | grep -E '^[a-z]+[0-9]:|inet '"
    python3 pfssh.py 10.10.20.252 ping -c2 -W2 172.16.20.2
    python3 pfssh.py --auto-add-host-key 10.10.20.253 "ping -c2 -W2 172.16.20.1"

Note: ``pkg install -y pfSense-pkg-sudo`` was attempted through this
helper in the original session. It needs working DNS/Internet via the
WAN path, which is still unresolved (#13, sudo package #14) — see
README.en.md in this directory.
"""

import argparse
import contextlib
import getpass
import os
import sys
import threading
from pathlib import Path


def read_channels(stdout, stderr, channel=None) -> tuple[bytes, bytes]:
    """Drain both concurrently (sequential reads can deadlock); daemon threads, on error/Ctrl-C close channel and re-raise."""
    if channel is None:
        channel = getattr(stdout, "channel", None) or getattr(stderr, "channel", None)
    chunks, errors = {}, {}
    def drain(name, stream):
        try:
            chunks[name] = stream.read()
        except Exception as exc:  # re-raised in caller thread
            errors[name] = exc
    threads = [threading.Thread(target=drain, args=("stdout", stdout), daemon=True), threading.Thread(target=drain, args=("stderr", stderr), daemon=True)]
    for thread in threads:
        thread.start()
    try:
        while any(t.is_alive() for t in threads):
            for thread in threads:
                thread.join(timeout=0.1)
            if errors:
                break
    except BaseException:
        if channel is not None:
            with contextlib.suppress(Exception):
                channel.close()
        raise
    if errors:
        if channel is not None:
            with contextlib.suppress(Exception):
                channel.close()
        raise next(iter(errors.values()))
    return chunks.get("stdout", b""), chunks.get("stderr", b"")


def prepare_tofu_known_hosts(path: Path) -> None:
    """Create missing known_hosts (dir 0700/file 0600) for TOFU; never touch existing."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not path.exists():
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
        type=int,
        default=22,
        help="SSH port (default: %(default)s)",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=15,
        help="connection timeout in seconds (default: %(default)s)",
    )
    parser.add_argument(
        "--command-timeout",
        type=int,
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
    except KeyboardInterrupt:
        client.close()  # read_channels already closed the channel (daemon readers)
        raise
    except Exception as exc:
        print(f"SSH COMMAND FAIL {args.host}: {exc}", file=sys.stderr)
        client.close()
        return 1
    if out_text:
        print(out_text, end="" if out_text.endswith("\n") else "\n")
    if err_text.strip():
        print("STDERR:", err_text)
    client.close()
    return status


if __name__ == "__main__":
    sys.exit(main())
