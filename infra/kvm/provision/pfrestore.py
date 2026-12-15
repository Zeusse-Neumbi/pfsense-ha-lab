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
success indication and no error indication, or the full-restore
reboot notice (``The firewall configuration has been changed.`` /
``The firewall is now rebooting.``), which is treated as success and
never triggers a verification download while the node is rebooting.
When the wording is otherwise ambiguous, a follow-up config download
must match the bytes this invocation uploaded (captured before the
POST, never re-read from the input path, which another process may
rewrite meanwhile) under the comparison scope of
``canonical_xml(..., exclude_regenerated=True)``: the whole document
canonically, except top-level ``<rrddata>``/``<sshdata>`` sections,
which pfSense strips from the config after a restore and (for RRD
data) appends afresh on download — regenerated content, not
preserved configuration. The ambiguous-response readback downloads
the node's full live config, which can contain secrets absent from
the upload, so it runs **only over TLS-verified HTTPS** (an
``https://`` base URL with ``--ca-file``): over an unverified
session (the default self-signed lab GUI without ``--ca-file``, or
plaintext ``http://``) an interceptor could compromise that
readback's confidentiality and integrity, so an ambiguous response
then fails *without* any download — pass ``--ca-file`` with a
trusted bundle to enable the readback, or establish the node's
state by another verified route. Explicit success, the
full-restore reboot notice, and classified errors never fetch the
live config. Timeouts and unresolved ambiguous responses return
non-zero. A refusal does not undo an upload the node may already
have applied: establish the node's current state (wait out any
reboot, then check the GUI/downloaded config) before retrying or
rebooting anything.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import io
import os
import re
import sys
import urllib.parse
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
# Full-restore reboot notice printed by diag_backup.php when the
# restore subsystem is dirty (both sentences together, verified
# against pfSense 2.7.x upstream). A bare "reboot" (e.g. the nav
# link) is NOT enough; both exact sentences must appear.
REBOOT_NOTICE_PATTERNS = (
    r"the firewall configuration has been changed",
    r"the firewall is now rebooting",
)
# Top-level sections pfSense does not preserve as config content: it
# strips <rrddata>/<sshdata> from the stored config after a restore
# and appends current RRD data afresh on download. Excluded from the
# restore-verification comparison only (see canonical_xml).
REGENERATED_TOP_LEVEL = frozenset({"rrddata", "sshdata"})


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


def strip_html(html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", html)
    return re.sub(r"\s+", " ", text).strip()


def classify_restore_response(html: str, status_code: int) -> tuple[str, str]:
    """Classify a restore POST response.

    Returns ``("success", reason)``, ``("error", reason)`` or
    ``("ambiguous", reason)``. ``ambiguous`` must be resolved by the
    caller with a verification download (or treated as failure);
    it is never success on its own. (The exact full-restore reboot
    notice — both sentences — is success, not ambiguous.)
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
    # pfSense page carries a Reboot nav link. Only the exact
    # full-restore reboot notice (both sentences) counts, and it is
    # checked here so main() never downloads from a rebooting node.
    # Other ambiguous responses fall through to the
    # verification-download path in main().
    if error_hit is not None:
        return "error", f"error wording matched /{error_hit}/"
    if all(re.search(pat, text) for pat in REBOOT_NOTICE_PATTERNS):
        return (
            "success",
            "full-restore reboot notice matched "
            "('firewall configuration has been changed' / "
            "'firewall is now rebooting')",
        )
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


def _resolve_verify(session, verify: str | bool | None) -> str | bool:
    """Effective per-request ``verify`` for one GUI request.

    An explicit ``verify`` (``main`` passes the operator-selected
    ``--ca-file`` bundle, or ``False`` when none was given) always
    wins. Legacy callers that pass none fall back to the session's
    own setting, then to the Requests default (``True``).
    """
    if verify is not None:
        return verify
    session_verify = getattr(session, "verify", True)
    return session_verify if isinstance(session_verify, (str, bool)) else True


def login(
    session,
    base: str,
    username: str,
    password: str,
    timeout: int,
    verify: str | bool | None = None,
) -> None:
    """Log in to the pfSense GUI, preserving the recovered form fields."""
    resolved_verify = _resolve_verify(session, verify)
    page = session.get(
        base + "/index.php", timeout=timeout, verify=resolved_verify
    )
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
        verify=resolved_verify,
    )
    response.raise_for_status()
    if "usernamefld" in getattr(response, "text", ""):
        raise RuntimeError(
            "login failed (still on the login form); "
            "check PFSENSE_USER/PFSENSE_PASSWORD"
        )


def backup_csrf(
    session, base: str, timeout: int, verify: str | bool | None = None
) -> str:
    """Fetch a fresh CSRF token from the backup/restore page."""
    page = session.get(
        base + "/diag_backup.php",
        timeout=timeout,
        verify=_resolve_verify(session, verify),
    )
    page.raise_for_status()
    if "usernamefld" in page.text:
        raise RuntimeError(
            "login failed (diag_backup.php still shows the login form); "
            "check PFSENSE_USER/PFSENSE_PASSWORD"
        )
    return extract_csrf(page.text, "diag_backup.php")


def download_config_bytes(
    session, base: str, timeout: int, verify: str | bool | None = None
) -> bytes:
    """Download the node's current config.xml (verification path)."""
    csrf = backup_csrf(session, base, timeout, verify=verify)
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
        verify=_resolve_verify(session, verify),
    )
    response.raise_for_status()
    body = response.content
    if not body.lstrip().startswith(b"<?xml"):
        raise RuntimeError("verification download is not an XML config")
    return body


def canonical_xml(data: bytes, *, exclude_regenerated: bool = False) -> str:
    """Canonical form of an XML document for semantic comparison.

    With ``exclude_regenerated=True`` (restore-verification scope
    only), top-level ``<rrddata>``/``<sshdata>`` sections are dropped
    before canonicalizing: pfSense strips them from the stored
    config after a restore and appends current RRD data on download,
    so they are regenerated content that can never match the
    uploaded bytes. Every other element/attribute/text must still
    match canonically — this does not weaken any other comparison.
    """
    if not exclude_regenerated:
        return ET.canonicalize(data.decode("utf-8", errors="replace"))
    root = ET.fromstring(data)
    for child in list(root):
        if child.tag in REGENERATED_TOP_LEVEL:
            root.remove(child)
    return ET.canonicalize(ET.tostring(root, encoding="unicode"))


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
            "wording and is not the full-restore reboot notice, "
            "re-download the config and require a canonical XML "
            "match (excluding regenerated top-level "
            "<rrddata>/<sshdata>) with the bytes this invocation "
            "uploaded (default: on). The readback runs only over "
            "TLS-verified HTTPS (https base URL plus --ca-file); "
            "without verified TLS an ambiguous response fails "
            "without downloading the live config"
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
    # Capture the exact bytes this invocation will upload, up front.
    # Verification below compares against these bytes — never re-reads
    # the input path — because another process (e.g. the base-config
    # generator) may rewrite that path while we await confirmation.
    uploaded_bytes = args.config.read_bytes()
    try:
        ET.fromstring(uploaded_bytes)
    except ET.ParseError as exc:
        parser.error(f"config file is not well-formed XML: {exc}")
    password = resolve_password(parser)

    requests = import_requests()
    session = requests.Session()
    # Pass the selected bundle on every request as well as on the
    # session: REQUESTS_CA_BUNDLE/CURL_CA_BUNDLE in the environment
    # would otherwise override session.verify and discard --ca-file,
    # so the GUI (including the live-config readback below) could be
    # authenticated against an ambient bundle instead of the
    # operator-selected one. Per-request verify wins over the
    # environment. With no --ca-file this stays explicitly False,
    # preserving the default unverified lab behaviour.
    ca_verify: str | bool = (
        str(args.ca_file) if args.ca_file is not None else False
    )
    session.verify = ca_verify
    if args.ca_file is None:
        warnings.filterwarnings(
            "ignore", message="Unverified HTTPS request"
        )
        print(
            "warning: TLS verification disabled for the lab GUI "
            "(self-signed certificate); pass --ca-file to verify",
            file=sys.stderr,
        )

    try:
        login(
            session,
            base,
            args.username,
            password,
            args.timeout,
            verify=ca_verify,
        )
        csrf = backup_csrf(session, base, args.timeout, verify=ca_verify)
        print(
            f"uploading {len(uploaded_bytes)} bytes from {args.config} "
            f"sha256={hashlib.sha256(uploaded_bytes).hexdigest()}"
        )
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
                    io.BytesIO(uploaded_bytes),
                    "text/xml",
                )
            },
            timeout=args.timeout,
            verify=ca_verify,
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
        if "reboot notice" in reason:
            print(
                "restore confirmed by full-restore reboot notice; "
                "the node is rebooting, so no verification download "
                "was attempted — wait for the reboot to finish and "
                "verify the GUI/SSH before relying on this node"
            )
        else:
            print(
                "restore confirmed by explicit success wording; "
                "reboot the node if the GUI asks for it"
            )
        return 0
    if outcome == "error":
        print(f"error: restore failed: {reason}", file=sys.stderr)
        return 1

    # Ambiguous: only a verification download that canonically matches
    # the uploaded bytes (robust confirmation) may turn this into
    # success. Timeouts/errors here are failures, never success. A
    # refusal does not undo an upload the node may already have
    # applied, so the operator must establish the node's current
    # state before retrying or rebooting.
    recovery = (
        "refusing to report success; this refusal does not undo "
        "any upload the node may have applied — establish the "
        "node's current state (wait out any reboot, then check the "
        "GUI/downloaded config) before retrying or rebooting"
    )
    if not args.verify_download:
        print(
            "error: ambiguous restore response and "
            f"--no-verify-download given; {recovery}",
            file=sys.stderr,
        )
        return 1
    # The readback transfers the node's full live config (secrets
    # beyond the upload). Only fetch it over TLS-verified HTTPS:
    # without --ca-file the session does not authenticate the GUI
    # (session.verify=False), and http:// has no TLS at all, so an
    # interceptor could read or forge the readback. Fail closed
    # (no download) and leave the ambiguous result unconfirmed.
    tls_verified = (
        args.ca_file is not None
        and urllib.parse.urlparse(base).scheme.lower() == "https"
    )
    if not tls_verified:
        print(
            "error: ambiguous restore response and no TLS-verified "
            "HTTPS (--ca-file with an https:// base URL) for the "
            "verification readback; refusing to download the live "
            "config over an unverified session — pass --ca-file "
            f"with a trusted CA bundle to enable it; {recovery}",
            file=sys.stderr,
        )
        return 1
    try:
        downloaded = download_config_bytes(
            session, base, args.timeout, verify=ca_verify
        )
        uploaded_canonical = canonical_xml(
            uploaded_bytes, exclude_regenerated=True
        )
        downloaded_canonical = canonical_xml(
            downloaded, exclude_regenerated=True
        )
    except Exception as exc:  # timeouts/request errors must not succeed
        print(
            f"error: ambiguous restore response and verification "
            f"download failed: {exc}; {recovery}",
            file=sys.stderr,
        )
        return 1
    if downloaded_canonical == uploaded_canonical:
        print(
            "restore confirmed by verification download "
            "(canonical XML, excluding regenerated "
            "<rrddata>/<sshdata>, matches the uploaded bytes); "
            "reboot the node if the GUI asks for it"
        )
        return 0
    print(
        "error: ambiguous restore response and verification download "
        f"does not match the uploaded bytes; {recovery}",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
