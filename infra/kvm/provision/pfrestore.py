#!/usr/bin/python3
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
    /usr/bin/python3 pfrestore.py https://10.10.20.252 \
        ~/.local/share/pfsense-ha-lab/configs/fw1-base.xml
    /usr/bin/python3 pfrestore.py https://10.10.20.253 \
        ~/.local/share/pfsense-ha-lab/configs/fw2-base.xml

Success criteria (HTTP < 400 alone is *not* enough — pfSense error
pages are often HTTP 200): the response must contain an explicit
success/reboot-after-restore indication and no error indication, or,
when the wording is ambiguous, a follow-up config download must
canonically match the restored file (see ``classify_restore_response``
and the ``--verify-download``/``--no-verify-download`` options).
Timeouts and ambiguous responses return non-zero.
"""

from __future__ import annotations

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

# Explicit restore-success wording vs. error wording. pfSense returns
# HTTP 200 for both, so status alone proves nothing.
SUCCESS_PATTERNS = (
    r"successfully restored",
    r"restored successfully",
    r"configuration (was )?restored",
    r"configuration .*?\brestored\b",
    r"config(uration)? .*success",
    r"restore successful",
    r"restore .* (complete|successful)",
    r"successfully applied",
    r"applied successfully",
)
ERROR_PATTERNS = (
    r"an error occurred",
    r"error occurred",
    r"failed to restore",
    r"restore failed",
    r"invalid (config|configuration|csrf|input)",
    r"csrf.*(invalid|failed|mismatch)",
    r"authentication failed",
    r"permission denied",
    r"unauthori[sz]ed",
    r"no config(uration)? file",
    r"error:\s*\S",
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


def ensure_private_parent(path: Path) -> None:
    """Create ``path.parent`` (and missing ancestors) with mode 0700."""
    missing = []
    cursor = path.parent
    while not cursor.exists():
        missing.append(cursor)
        if cursor.parent == cursor:
            break
        cursor = cursor.parent
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    for directory in missing:
        directory.chmod(0o700)


def write_private(path: Path, data: bytes) -> None:
    """Write ``data`` mode 0600 from creation (``fchmod`` before writing)."""
    ensure_private_parent(path)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            if written == 0:
                raise OSError(f"short write to {path}")
            view = view[written:]
    finally:
        os.close(fd)


def strip_html(html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", html)
    return re.sub(r"\s+", " ", text).strip()


def classify_restore_response(html: str, status_code: int) -> tuple[str, str]:
    """Classify a restore POST response.

    Returns ``("success", reason)``, ``("error", reason)`` or
    ``("ambiguous", reason)``. ``ambiguous`` must be resolved by the
    caller with a verification download (or treated as failure);
    it is never success on its own.
    """
    if status_code >= 400:
        return "error", f"HTTP {status_code}"
    text = strip_html(html).lower()
    if "usernamefld" in html:
        return "error", "response is still the login form (login failed)"
    success_hit = next(
        (pat for pat in SUCCESS_PATTERNS if re.search(pat, text)), None
    )
    error_hit = next(
        (pat for pat in ERROR_PATTERNS if re.search(pat, text)), None
    )
    # Note: a bare "reboot" mention does NOT count as success — every
    # pfSense page carries a Reboot nav link. Ambiguous responses fall
    # through to the verification-download path in main().
    if error_hit is not None:
        return "error", f"error wording matched /{error_hit}/"
    if success_hit is not None:
        return "success", f"success wording matched /{success_hit}/"
    return "ambiguous", "no explicit success or error wording in response"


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


def download_config_bytes(session, base: str, timeout: int) -> bytes:
    """Download the node's current config.xml (verification path)."""
    csrf = backup_csrf(session, base, timeout)
    response = session.post(
        base + "/diag_backup.php",
        data={
            "__csrf_magic": csrf,
            "download": "Download configuration as XML",
            "backuparea": "",
            "restorearea": "",
            "conffile": "",
        },
        timeout=timeout,
    )
    response.raise_for_status()
    body = response.content
    if not body.lstrip().startswith(b"<?xml"):
        raise RuntimeError("verification download is not an XML config")
    return body


def canonical_xml(data: bytes) -> str:
    """Canonical form of an XML document for semantic comparison."""
    return ET.canonicalize(data.decode("utf-8", errors="replace"))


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
        type=positive_int,
        default=60,
        help="HTTP timeout in seconds (default: %(default)s)",
    )
    parser.add_argument(
        "--verify-download",
        dest="verify_download",
        action="store_true",
        default=True,
        help=(
            "when the restore response has no explicit success "
            "wording, re-download the config and require a canonical "
            "XML match with the restored file (default: on)"
        ),
    )
    parser.add_argument(
        "--no-verify-download",
        dest="verify_download",
        action="store_false",
        help=(
            "do not use the verification download; ambiguous "
            "responses then fail instead of succeeding"
        ),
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
    if is_inside(args.config, REPO_ROOT):
        parser.error(
            "config file is inside the repository; pfSense configs "
            "contain secrets and must be kept outside it "
            f"(e.g. ~/.local/share/pfsense-ha-lab/configs/): {args.config}"
        )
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
        write_private(
            args.response_html, response.text.encode("utf-8")
        )
        print(f"saved response HTML to {args.response_html}")

    # HTTP < 400 alone is NOT success (pfSense error pages return 200).
    outcome, reason = classify_restore_response(
        response.text, response.status_code
    )
    print(f"restore outcome: {outcome} ({reason})")
    if outcome == "success":
        print(
            "restore confirmed by explicit success wording; "
            "reboot the node if the GUI asks for it"
        )
        return 0
    if outcome == "error":
        print(f"error: restore failed: {reason}", file=sys.stderr)
        return 1

    # Ambiguous: only a verification download that canonically matches
    # the restored file (robust confirmation) may turn this into
    # success. Timeouts/errors here are failures, never success.
    if not args.verify_download:
        print(
            "error: ambiguous restore response and "
            "--no-verify-download given; refusing to report success",
            file=sys.stderr,
        )
        return 1
    try:
        downloaded = download_config_bytes(session, base, args.timeout)
        local_canonical = canonical_xml(args.config.read_bytes())
        downloaded_canonical = canonical_xml(downloaded)
    except Exception as exc:  # timeouts/request errors must not succeed
        print(
            f"error: ambiguous restore response and verification "
            f"download failed: {exc}",
            file=sys.stderr,
        )
        return 1
    if downloaded_canonical == local_canonical:
        print(
            "restore confirmed by verification download "
            "(canonical XML matches the restored config); "
            "reboot the node if the GUI asks for it"
        )
        return 0
    print(
        "error: ambiguous restore response and verification download "
        "does not match the restored config; refusing to report success",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
