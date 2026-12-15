#!/usr/bin/python3
"""Download a pfSense config.xml from the GUI backup page.

Reconstructed from the Dec 15 helper that lived in /tmp and was lost on
reboot. The recovered flow is preserved: log in to the pfSense GUI
(self-signed TLS), fetch a fresh ``__csrf_magic`` token from
``diag_backup.php``, and POST the "Download configuration as XML"
action. The pfSense 2.7.2 login form fields are ``usernamefld`` /
``passwordfld`` (the first export probe used the wrong field names and
was corrected in-session; see pfexport.py).

Secrets are never hardcoded: the user comes from ``PFSENSE_USER``
(default ``admin``) and the password from ``PFSENSE_PASSWORD``, or is
prompted with getpass on an interactive terminal. The downloaded
config is a secret: it is written outside the repository by default
(``~/.local/share/pfsense-ha-lab/configs/<host>-config.xml``), mode
0600, and writing inside the repo is refused.

Examples:
    export PFSENSE_PASSWORD='...'
    /usr/bin/python3 pfdownload.py https://10.10.20.252
    /usr/bin/python3 pfdownload.py https://10.10.20.253 \
        --output ~/.local/share/pfsense-ha-lab/configs/fw2-config.xml
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import os
import re
import sys
import urllib.parse
import warnings
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
STATE_DIR = Path(
    os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")
) / "pfsense-ha-lab"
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
    """Write ``data`` to ``path`` mode 0600 from the moment of creation.

    Uses ``os.open(..., 0o600)`` + ``fchmod`` *before* writing so a
    pre-existing file never keeps a wider mode during the write, and a
    partial-write loop so no bytes are silently dropped.
    """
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


def login(session, base: str, username: str, password: str, timeout: int) -> None:
    """Log in to the pfSense GUI, preserving the recovered form fields."""
    page = session.get(base + "/index.php", timeout=timeout)
    page.raise_for_status()
    csrf = extract_csrf(page.text, "login page")
    response = session.post(
        base + "/index.php",
        data={
            "usernamefld": username,
            "passwordfld": password,
            "__csrf_magic": csrf,
            "login": "Login",
        },
        timeout=timeout,
    )
    response.raise_for_status()
    if "usernamefld" in getattr(response, "text", ""):
        raise RuntimeError(
            "login failed (still on the login form); "
            "check PFSENSE_USER/PFSENSE_PASSWORD"
        )


def backup_csrf(session, base: str, timeout: int) -> str:
    """Fetch a fresh CSRF token from the backup/restore page."""
    page = session.get(base + "/diag_backup.php", timeout=timeout)
    page.raise_for_status()
    if "usernamefld" in page.text:
        raise RuntimeError(
            "login failed (diag_backup.php still shows the login form); "
            "check PFSENSE_USER/PFSENSE_PASSWORD"
        )
    return extract_csrf(page.text, "diag_backup.php")


def is_inside(path: Path, directory: Path) -> bool:
    """Return True when the resolved ``path`` is under ``directory``."""
    try:
        path.resolve().relative_to(directory.resolve())
    except ValueError:
        return False
    return True


def default_output(base: str) -> Path:
    host = urllib.parse.urlparse(base).hostname or "fw1"
    host = re.sub(r"[^A-Za-z0-9_.-]+", "_", host)
    return STATE_DIR / "configs" / f"{host}-config.xml"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Download config.xml from a pfSense GUI "
            "(diag_backup.php) using PFSENSE_USER / PFSENSE_PASSWORD."
        ),
        epilog=(
            "The GUI uses a self-signed certificate: TLS is not verified "
            "unless --ca-file is given (a warning is printed). Outputs "
            "default outside the repo and are written mode 0600."
        ),
    )
    parser.add_argument(
        "base",
        nargs="?",
        default="https://10.10.20.252",
        help="pfSense GUI base URL, FW1 LAN by default (default: %(default)s)",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help=(
            "output config path, outside the repo "
            "(default: ~/.local/share/pfsense-ha-lab/configs/<host>-config.xml)"
        ),
    )
    parser.add_argument(
        "--username",
        default=os.environ.get("PFSENSE_USER", "admin"),
        help="GUI user (default: $PFSENSE_USER or 'admin')",
    )
    parser.add_argument(
        "--timeout",
        type=positive_int,
        default=30,
        help="HTTP timeout in seconds (default: %(default)s)",
    )
    parser.add_argument(
        "--ca-file",
        type=Path,
        default=None,
        help="CA bundle to verify the GUI certificate against (optional)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    base = args.base.rstrip("/")
    output = args.output or default_output(base)
    if is_inside(output, REPO_ROOT):
        parser.error(
            "--output is inside the repository; config.xml contains "
            "secrets and must never be committed — keep it outside "
            f"(e.g. {STATE_DIR / 'configs'})"
        )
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
        login(session, base, args.username, password, args.timeout)
        csrf = backup_csrf(session, base, args.timeout)
        response = session.post(
            base + "/diag_backup.php",
            data={
                "__csrf_magic": csrf,
                "download": "Download configuration as XML",
                "backuparea": "",
                "restorearea": "",
                "conffile": "",
            },
            timeout=args.timeout,
        )
        response.raise_for_status()
    except (requests.RequestException, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    body = response.content
    if not body.lstrip().startswith(b"<?xml"):
        print(
            "error: response is not an XML config (login may have "
            "failed); nothing written",
            file=sys.stderr,
        )
        return 1

    write_private(output, body)
    digest = hashlib.sha256(body).hexdigest()
    print(f"download status {response.status_code} bytes {len(body)}")
    print(f"saved {output} sha256={digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
