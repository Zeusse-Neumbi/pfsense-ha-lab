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
CA_ENV_VARS = ("REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE")
REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
REGENERATED_TOP_LEVEL = frozenset({"rrddata", "sshdata"})
ERROR_RE = re.compile(r"could not be restored|couldn't be restored|cannot be restored|\bnot (?:be )?restored\b|file upload error|\bunsuccessful\b|\bnot successful\b|an error occurred|error occurred|failed to restore|restore failed"
                      r"|invalid (?:config|configuration|csrf|input)|csrf.*(?:invalid|failed|mismatch)|authentication failed|permission denied|unauthori[sz]ed|no config(?:uration)? file|\berror:\s*\S")
SUCCESS_RE = re.compile(r"successfully restored|restored successfully|configuration (?:was|has been|is) (?:successfully )?restored\b|configuration restored(?: successfully)?\b|config(?:uration)?\b[^.]{0,40}?\bsuccess\w*"
                        r"|restore (?:was|has been|is )?(?:complete|completed|successful)\b|restore (?:complete|completed|successful)\b|successfully applied|applied successfully")
REBOOT_NOTICE_PATTERNS = (r"the firewall configuration has been changed", r"the firewall is now rebooting")


def classify_restore_response(html: str, status_code: int) -> tuple[str, str]:
    """Return ("success"|"error"|"ambiguous", reason); ambiguous is not success."""
    if status_code >= 400:
        return "error", f"HTTP {status_code}"
    if "usernamefld" in html:
        return "error", "response is still the login form (login failed)"
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip().lower()
    hit = ERROR_RE.search(text)
    if hit:
        return "error", f"error wording matched /{hit.group(0)}/"
    if all(re.search(pat, text) for pat in REBOOT_NOTICE_PATTERNS):
        return "success", "full-restore reboot notice matched"
    if SUCCESS_RE.search(text):
        return "success", "explicit success wording matched"
    return "ambiguous", "no explicit success or error wording in response"


def ensure_private_parent(path: Path) -> Path:
    """Create missing parents mode 0700; return resolved path to write to."""
    parent = path.parent.resolve()
    created = not parent.exists()
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if created:
        parent.chmod(0o700)
    return parent / path.name


def write_private(path: Path, data: bytes) -> None:
    """Write data mode 0600 from creation (fchmod before writing)."""
    fd = os.open(ensure_private_parent(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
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


def env_ca_bundle(environ=None) -> str | None:
    """Validated env CA bundle (file or dir), or None; invalid raises ValueError."""
    env = os.environ if environ is None else environ
    for name in CA_ENV_VARS:
        value = env.get(name)
        if not value:
            continue
        candidate = Path(value).expanduser()
        if not os.access(candidate, os.R_OK) or not (candidate.is_file() or candidate.is_dir()):
            raise ValueError(f"{name}={value!r} is not an existing readable file or directory; fix it or unset it (not silently ignoring a configured CA bundle)")
        return str(candidate)
    return None


def resolve_ca_verify(ca_file: Path | None, environ=None) -> str | bool:
    """Explicit --ca-file wins, else validated env bundle, else False."""
    if ca_file is not None:
        return str(ca_file)
    bundle = env_ca_bundle(environ)
    return bundle if bundle is not None else False


def _resolve_verify(session, verify: str | bool | None) -> str | bool:
    """Per-request verify: explicit arg wins, else session/default True."""
    if verify is not None:
        return verify
    value = getattr(session, "verify", True)
    return value if isinstance(value, (str, bool)) else True


def login(session, base, username, password, timeout, verify=None) -> None:
    """Log in to the pfSense GUI, preserving the recovered form fields."""
    resolved = _resolve_verify(session, verify)
    page = session.get(base + "/index.php", timeout=timeout, verify=resolved)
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
        verify=resolved,
    )


def backup_csrf(session, base, timeout, verify=None) -> str:
    """Fetch a fresh CSRF token from the backup/restore page."""
    page = session.get(base + "/diag_backup.php", timeout=timeout, verify=_resolve_verify(session, verify))
    page.raise_for_status()
    if "usernamefld" in page.text:
        raise RuntimeError("login failed (diag_backup.php shows login form); check credentials")
    return extract_csrf(page.text, "diag_backup.php")


def _effective_port(parsed) -> int | None:
    try:
        return parsed.port or {"https": 443, "http": 80}.get(parsed.scheme.lower())
    except ValueError:
        return None


def _same_origin_https(url, base) -> bool:
    """True only for https on base's host/effective port, without userinfo."""
    try:
        target, origin = urllib.parse.urlparse(url), urllib.parse.urlparse(base)
        ports = (_effective_port(target), _effective_port(origin))
    except ValueError:
        return False
    if target.scheme.lower() != "https" or origin.scheme.lower() != "https":
        return False
    if target.username or target.password or origin.username or origin.password:
        return False
    return bool(target.hostname and origin.hostname) and ports[0] is not None and ports[0] == ports[1] and target.hostname.lower() == origin.hostname.lower()


def _readback_request(session, base, method, url, *, data=None, files_factory=None, timeout, verify=None):
    """Upload/readback request: follow only same-origin HTTPS redirects manually."""
    method = method.upper()
    for _hop in range(6):
        resolved_verify = _resolve_verify(session, verify)
        if method == "GET":
            response = session.get(url, timeout=timeout, verify=resolved_verify, allow_redirects=False)
        elif method == "POST":
            extra = {"files": files_factory()} if files_factory else {}
            response = session.post(url, data=data, timeout=timeout, verify=resolved_verify, allow_redirects=False, **extra)
        else:  # pragma: no cover - only GET/POST used
            raise RuntimeError(f"unsupported method: {method}")
        if response.status_code not in REDIRECT_STATUSES:
            final = getattr(response, "url", None)
            if isinstance(final, str) and final and urllib.parse.urlparse(base).scheme.lower() == "https" and not _same_origin_https(final, base):
                raise RuntimeError(f"refusing cross-origin/non-HTTPS final URL {final!r} (base {base!r})")
            return response
        location = (getattr(response, "headers", None) or {}).get("Location") or (getattr(response, "headers", None) or {}).get("location")
        if not location:
            raise RuntimeError(f"redirect from {url} has no Location; refusing it")
        resolved = urllib.parse.urljoin(url, str(location))
        if not _same_origin_https(resolved, base):
            raise RuntimeError(f"refusing redirect from {url} to cross-origin/non-HTTPS {resolved} (base {base!r})")
        if response.status_code in (301, 302, 303) and method == "POST":
            if files_factory is not None:
                raise RuntimeError("refusing method-changing redirect for the upload")
            method, data = "GET", None
        url = resolved
    raise RuntimeError(f"request to {url} exceeded redirect limit; refusing it")


def download_config_bytes(session, base, timeout, verify=None) -> bytes:
    """Download live config via the same-origin-only readback."""
    page = _readback_request(session, base, "GET", base + "/diag_backup.php", timeout=timeout, verify=verify)
    page.raise_for_status()
    response = _readback_request(
        session, base, "POST", base + "/diag_backup.php", timeout=timeout, verify=verify,
        data={"__csrf_magic": extract_csrf(page.text, "diag_backup.php (readback)"), "download": "Download configuration as XML", "backuparea": "", "restorearea": "", "conffile": ""},
    )
    response.raise_for_status()
    if not response.content.lstrip().startswith(b"<?xml"):
        raise RuntimeError("verification download is not an XML config")
    return response.content


def canonical_xml(data: bytes, *, exclude_regenerated: bool = False) -> str:
    """Canonical XML; optionally drop regenerated top-level rrddata/sshdata."""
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
            "unless --ca-file or a valid REQUESTS_CA_BUNDLE/CURL_CA_BUNDLE bundle is given. Restoring "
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
    parser.add_argument("--verify-download", dest="verify_download", action="store_true", default=True, help="ambiguous response: verify by downloading config and matching uploaded bytes (default: on, TLS-verified HTTPS only)")
    parser.add_argument("--no-verify-download", dest="verify_download", action="store_false", help="ambiguous responses fail without a verification download")
    parser.add_argument(
        "--ca-file",
        type=Path,
        default=None,
        help="CA bundle file or directory (wins over REQUESTS_CA_BUNDLE/CURL_CA_BUNDLE env bundle)",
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
        parser.error(f"config file is inside the repository (secrets must stay outside it): {args.config}")
    if not args.config.is_file():
        parser.error(f"config file not found: {args.config}")
    if args.ca_file is not None and not (args.ca_file.is_file() or args.ca_file.is_dir()):
        parser.error(f"CA file or directory not found: {args.ca_file}")
    if args.response_html is not None and is_inside(
        args.response_html, REPO_ROOT
    ):
        parser.error("--response-html must be outside the repository")
    uploaded_bytes = args.config.read_bytes()  # captured once; never re-read
    try:
        ET.fromstring(uploaded_bytes)
    except ET.ParseError as exc:
        parser.error(f"config file is not well-formed XML: {exc}")
    password = resolve_password(parser)
    try:
        ca_verify = resolve_ca_verify(args.ca_file)
    except ValueError as exc:
        parser.error(str(exc))

    requests = import_requests()
    session = requests.Session()
    session.verify = ca_verify
    if ca_verify is False:
        warnings.filterwarnings(
            "ignore", message="Unverified HTTPS request"
        )
        print(
            "warning: TLS verification disabled for the lab GUI "
            "(self-signed certificate); pass --ca-file or set REQUESTS_CA_BUNDLE/CURL_CA_BUNDLE to verify",
            file=sys.stderr,
        )

    try:
        login(session, base, args.username, password, args.timeout, verify=ca_verify)
        csrf = backup_csrf(session, base, args.timeout, verify=ca_verify)
        print(f"uploading {len(uploaded_bytes)} bytes from {args.config} sha256={hashlib.sha256(uploaded_bytes).hexdigest()}")
        response = _readback_request(
            session, base, "POST", base + "/diag_backup.php", timeout=args.timeout, verify=ca_verify,
            data={"__csrf_magic": csrf, "restore": "Restore Configuration", "restorearea": "", "backuparea": ""},
            files_factory=lambda: {"conffile": (args.config.name, io.BytesIO(uploaded_bytes), "text/xml")},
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
        write_private(args.response_html, response.text.encode("utf-8"))
        print(f"saved response HTML to {args.response_html}")
    outcome, reason = classify_restore_response(response.text, response.status_code)
    print(f"restore outcome: {outcome} ({reason})")
    if outcome == "success":
        if "reboot notice" in reason:
            print("restore confirmed by reboot notice; node is rebooting, no verification download attempted — wait and check GUI/SSH")
        else:
            print("restore confirmed by explicit success wording; reboot the node if the GUI asks for it")
        return 0
    if outcome == "error":
        print(f"error: restore failed: {reason}", file=sys.stderr)
        return 1
    recovery = "this refusal does not undo any upload the node may have applied — establish its state before retrying/rebooting"
    if not args.verify_download:
        print(f"error: ambiguous restore response and --no-verify-download given; {recovery}", file=sys.stderr)
        return 1
    if not (isinstance(ca_verify, str) and urllib.parse.urlparse(base).scheme.lower() == "https"):
        print(f"error: ambiguous restore response and no TLS-verified HTTPS for readback (pass --ca-file or set a valid env bundle); {recovery}", file=sys.stderr)
        return 1
    try:
        downloaded = download_config_bytes(session, base, args.timeout, verify=ca_verify)
        matches = canonical_xml(downloaded, exclude_regenerated=True) == canonical_xml(uploaded_bytes, exclude_regenerated=True)
    except (requests.RequestException, RuntimeError, ValueError, ET.ParseError, OSError) as exc:
        print(f"error: ambiguous restore response and verification download failed: {exc}; {recovery}", file=sys.stderr)
        return 1
    if not matches:
        print(f"error: ambiguous restore response and verification download does not match uploaded bytes; {recovery}", file=sys.stderr)
        return 1
    print("restore confirmed by verification download matching uploaded bytes; reboot if GUI asks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
