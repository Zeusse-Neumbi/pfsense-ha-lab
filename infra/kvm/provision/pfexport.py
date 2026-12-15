#!/usr/bin/python3
"""Probe the pfSense GUI backup page (diagnostic counterpart of pfdownload).

Reconstructed from the Dec 15 helper that lived in /tmp and was lost on
reboot. The original was an exploration script: log in, fetch
``diag_backup.php``, dump the HTML, and list the form field names so
the download/restore POST bodies could be built correctly. Its first
version used ``username``/``password`` for the login fields; the
corrected in-session version used ``usernamefld``/``passwordfld``,
which is what pfdownload.py and pfrestore.py preserve.

This version keeps the probe behaviour — it prints the backup page
status/length and its input/select field names — but does not print
CSRF tokens or save HTML by default. Use --save-html-dir (outside the
repo, mode 0600) when you need the raw pages for debugging.

Secrets come from ``PFSENSE_USER`` (default ``admin``) and
``PFSENSE_PASSWORD`` (or a getpass prompt), never from this file.

Examples:
    export PFSENSE_PASSWORD='...'
    /usr/bin/python3 pfexport.py https://10.10.20.252
    /usr/bin/python3 pfexport.py https://10.10.20.252 --save-html-dir /tmp/pf-export
"""

from __future__ import annotations

import argparse
import getpass
import os
import re
import sys
import warnings
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
CSRF_RE = re.compile(r'__csrf_magic[^>]*value="([^"]+)"')


def positive_int(value: str) -> int:
    """argparse type: an integer strictly greater than zero."""
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid integer value: {value}") from None
    if number <= 0:
        raise argparse.ArgumentTypeError(f"value must be positive: {value}")
    return number


def ensure_private_parent(path: Path) -> Path:
    """Create ``path.parent`` (and missing ancestors) with mode 0700.

    The parent is resolved first, so ``..`` components (or symlinks)
    cannot make a pre-existing directory look missing and get it
    chmodded: only directories that are genuinely created here are
    chmodded, and only ancestors at/above the resolved parent.
    Returns the resolved destination path; callers must write to
    that returned path, not the original, so a path such as
    ``missing/../configs/file`` (with ``missing`` absent) writes
    into the directory actually created instead of raising
    ``FileNotFoundError`` on the un-normalized path.
    """
    parent = path.parent.resolve()
    missing = []
    cursor = parent
    while not cursor.exists():
        missing.append(cursor)
        if cursor.parent == cursor:
            break
        cursor = cursor.parent
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    for directory in missing:
        directory.chmod(0o700)
    return parent / path.name


def write_private(path: Path, data: bytes) -> None:
    """Write ``data`` mode 0600 from creation (``fchmod`` before writing)."""
    resolved = ensure_private_parent(path)
    fd = os.open(resolved, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            if written == 0:
                raise OSError(f"short write to {resolved}")
            view = view[written:]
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


def is_inside(path: Path, directory: Path) -> bool:
    """Return True when the resolved ``path`` is under ``directory``."""
    try:
        path.resolve().relative_to(directory.resolve())
    except ValueError:
        return False
    return True


def save_html(path: Path, text: str) -> None:
    """Save a debug page outside the repo with mode 0600 from creation."""
    write_private(path, text.encode("utf-8"))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Probe a pfSense GUI backup page: log in and list the "
            "diag_backup.php form fields (diagnostic for pfdownload.py "
            "and pfrestore.py)."
        ),
        epilog=(
            "The GUI uses a self-signed certificate: TLS is not verified "
            "unless --ca-file is given (a warning is printed). Use "
            "pfdownload.py to actually save a config."
        ),
    )
    parser.add_argument(
        "base",
        nargs="?",
        default="https://10.10.20.252",
        help="pfSense GUI base URL, FW1 LAN by default (default: %(default)s)",
    )
    parser.add_argument(
        "--username",
        default=os.environ.get("PFSENSE_USER", "admin"),
        help="GUI user (default: $PFSENSE_USER or 'admin')",
    )
    parser.add_argument(
        "--timeout",
        type=positive_int,
        default=15,
        help="HTTP timeout in seconds (default: %(default)s)",
    )
    parser.add_argument(
        "--ca-file",
        type=Path,
        default=None,
        help="CA bundle to verify the GUI certificate against (optional)",
    )
    parser.add_argument(
        "--save-html-dir",
        type=Path,
        default=None,
        help=(
            "optional directory (outside the repo) for the after-login "
            "and backup-page HTML dumps, written mode 0600"
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    base = args.base.rstrip("/")
    if args.save_html_dir is not None and is_inside(args.save_html_dir, REPO_ROOT):
        parser.error("--save-html-dir must be outside the repository")
    if args.ca_file is not None and not args.ca_file.is_file():
        parser.error(f"CA file not found: {args.ca_file}")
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
        page = session.get(base + "/index.php", timeout=args.timeout)
        page.raise_for_status()
        csrf = extract_csrf(page.text, "login page")
        print(f"login csrf found: {bool(csrf)}")
        after_login = session.post(
            base + "/index.php",
            data={
                "usernamefld": args.username,
                "passwordfld": password,
                "__csrf_magic": csrf,
                "login": "Login",
            },
            timeout=args.timeout,
        )
        after_login.raise_for_status()
        print(f"after login: {after_login.status_code} {after_login.url}")
        backup_page = session.get(
            base + "/diag_backup.php", timeout=args.timeout
        )
        backup_page.raise_for_status()
        if "usernamefld" in backup_page.text:
            # Still on the login form: authentication failed. Never
            # report success (or dump "backup" fields) in this case.
            print(
                "error: login failed (backup page still shows the "
                "login form / usernamefld); check "
                "PFSENSE_USER/PFSENSE_PASSWORD",
                file=sys.stderr,
            )
            if args.save_html_dir is not None:
                save_html(
                    args.save_html_dir / "pf-after-login.html",
                    after_login.text,
                )
                save_html(
                    args.save_html_dir / "pf-backup.html", backup_page.text
                )
            return 1
    except (requests.RequestException, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(
        f"backup page: {backup_page.status_code} {len(backup_page.text)}"
    )
    for field in re.findall(r'<input[^>]*name="([^"]+)"', backup_page.text):
        print(f" input: {field}")
    for field in re.findall(r'<select[^>]*name="([^"]+)"', backup_page.text):
        print(f" select: {field}")

    if args.save_html_dir is not None:
        save_html(args.save_html_dir / "pf-after-login.html", after_login.text)
        save_html(args.save_html_dir / "pf-backup.html", backup_page.text)
        print(f"saved HTML dumps under {args.save_html_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
