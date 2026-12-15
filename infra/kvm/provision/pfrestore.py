#!/usr/bin/env python3
"""Restore a pfSense config.xml through the GUI backup/restore page.

Reconstructed from the Dec 15 helper that lived in /tmp and was lost on
reboot. The recovered flow is preserved: log in (``usernamefld`` /
``passwordfld``), fetch a fresh ``__csrf_magic`` from
``diag_backup.php``, POST the config as the ``conffile`` multipart
field with ``restore="Restore Configuration"``, then report the
reboot/success/error keywords from the stripped response. In the
original session the restored node was then rebooted from the host
with ``virsh -c qemu:///system reboot <node>``.

Secrets are never hardcoded: user from ``PFSENSE_USER`` (default
``admin``), password from ``PFSENSE_PASSWORD`` or a getpass prompt.
The config being restored is a secret — keep it outside the repo
(e.g. under ``~/.local/share/pfsense-ha-lab/configs/``, as written by
make_base_config.py) and never commit it.

Examples:
    export PFSENSE_PASSWORD='...'
    python3 pfrestore.py https://10.10.20.252 \
        ~/.local/share/pfsense-ha-lab/configs/fw1-base.xml
    python3 pfrestore.py https://10.10.20.253 \
        ~/.local/share/pfsense-ha-lab/configs/fw2-base.xml
"""

import argparse
import getpass
import os
import re
import sys
import warnings
import xml.etree.ElementTree as ET
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
CSRF_RE = re.compile(r'__csrf_magic[^>]*value="([^"]+)"')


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


def extract_csrf(html: str, stage: str) -> str:
    match = CSRF_RE.search(html)
    if not match:
        raise RuntimeError(f"no __csrf_magic token found at stage: {stage}")
    return match.group(1)


def import_requests():
    """Import requests lazily so --help works without it installed."""
    try:
        import requests
    except ImportError:
        print(
            "error: python3-requests is required "
            "(sudo apt install python3-requests, or pip install requests)",
            file=sys.stderr,
        )
        raise SystemExit(1) from None
    return requests


def login(session, base: str, username: str, password: str, timeout: int) -> None:
    """Log in to the pfSense GUI, preserving the recovered form fields."""
    page = session.get(base + "/index.php", timeout=timeout)
    page.raise_for_status()
    csrf = extract_csrf(page.text, "login page")
    session.post(
        base + "/index.php",
        data={
            "usernamefld": username,
            "passwordfld": password,
            "__csrf_magic": csrf,
            "login": "Login",
        },
        timeout=timeout,
    )


def backup_csrf(session, base: str, timeout: int) -> str:
    """Fetch a fresh CSRF token from the backup/restore page."""
    page = session.get(base + "/diag_backup.php", timeout=timeout)
    page.raise_for_status()
    return extract_csrf(page.text, "diag_backup.php")


def is_inside(path: Path, directory: Path) -> bool:
    """Return True when the resolved ``path`` is under ``directory``."""
    try:
        path.resolve().relative_to(directory.resolve())
    except ValueError:
        return False
    return True


def report_keywords(html: str) -> None:
    """Print response snippets around reboot/success/error keywords."""
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"\s+", " ", text)
    for keyword in ("reboot", "success", "error", "Warning", "configuration"):
        index = text.lower().find(keyword.lower())
        if index >= 0:
            print(keyword, ":", text[max(0, index - 80) : index + 160])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Restore a config.xml on a pfSense GUI "
            "(diag_backup.php) using PFSENSE_USER / PFSENSE_PASSWORD. "
            "Reboot the node afterwards if the GUI asks for it."
        ),
        epilog=(
            "The GUI uses a self-signed certificate: TLS is not verified "
            "unless --ca-file is given (a warning is printed). Restoring "
            "replaces the node's configuration; keep the config file "
            "outside the repository."
        ),
    )
    parser.add_argument(
        "base",
        nargs="?",
        default="https://10.10.20.252",
        help="pfSense GUI base URL, FW1 LAN by default (default: %(default)s)",
    )
    parser.add_argument(
        "config",
        type=Path,
        help="config XML file to restore (keep it outside the repo)",
    )
    parser.add_argument(
        "--username",
        default=os.environ.get("PFSENSE_USER", "admin"),
        help="GUI user (default: $PFSENSE_USER or 'admin')",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=60,
        help="HTTP timeout in seconds (default: %(default)s)",
    )
    parser.add_argument(
        "--ca-file",
        type=Path,
        default=None,
        help="CA bundle to verify the GUI certificate against (optional)",
    )
    parser.add_argument(
        "--response-html",
        type=Path,
        default=None,
        help=(
            "optional path (outside the repo) to save the restore "
            "response HTML for debugging; not saved by default"
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    base = args.base.rstrip("/")
    if not args.config.is_file():
        parser.error(f"config file not found: {args.config}")
    if args.ca_file is not None and not args.ca_file.is_file():
        parser.error(f"CA file not found: {args.ca_file}")
    if args.response_html is not None and is_inside(
        args.response_html, REPO_ROOT
    ):
        parser.error("--response-html must be outside the repository")
    try:
        ET.parse(args.config)
    except ET.ParseError as exc:
        parser.error(f"config file is not well-formed XML: {exc}")
    password = resolve_password(parser)

    requests = import_requests()
    session = requests.Session()
    if args.ca_file is None:
        session.verify = False
        warnings.filterwarnings(
            "ignore", message="Unverified HTTPS request"
        )
        print(
            "warning: TLS verification disabled for the lab GUI "
            "(self-signed certificate); pass --ca-file to verify",
            file=sys.stderr,
        )
    else:
        session.verify = str(args.ca_file)

    try:
        login(session, base, args.username, password, args.timeout)
        csrf = backup_csrf(session, base, args.timeout)
        with open(args.config, "rb") as config_file:
            response = session.post(
                base + "/diag_backup.php",
                data={
                    "__csrf_magic": csrf,
                    "restore": "Restore Configuration",
                    "restorearea": "",
                    "backuparea": "",
                },
                files={
                    "conffile": (
                        args.config.name,
                        config_file,
                        "text/xml",
                    )
                },
                timeout=args.timeout,
            )
    except (requests.RequestException, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(
        f"restore status {response.status_code} len {len(response.text)} "
        f"url {response.url}"
    )
    report_keywords(response.text)
    if args.response_html is not None:
        args.response_html.parent.mkdir(parents=True, exist_ok=True)
        args.response_html.write_text(response.text, encoding="utf-8")
        args.response_html.chmod(0o600)
        print(f"saved response HTML to {args.response_html}")
    if response.status_code >= 400:
        print("error: restore POST failed (HTTP >= 400)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
