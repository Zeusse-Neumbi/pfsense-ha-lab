#!/usr/bin/env python3
"""Repository hygiene check over git-tracked files only (offline, stdlib).

Fails if any tracked file is forbidden:
  - pfSense config backups: basename ``config.xml*``, ``*-config.xml`` or
    ``*-base.xml`` (case-insensitive), except KVM domain templates under
    ``infra/kvm/domain-*.xml``
  - disk/install artefacts: *.qcow2 *.iso *.img *.vdi *.vmdk
  - captures: *.pcap *.pcapng (hashes live in metadata.json instead)
  - vault.yml / vault.yaml, .env, .env.*, *.env.local (secrets)

Also scans tracked files for private keys, GitHub/AWS/Slack tokens and JWTs.
Files are decoded leniently (UTF-8 ignoring errors, latin-1, plus UTF-16
LE/BE when NUL bytes are present) so encoded secrets are not skipped, and
``git ls-files`` failures are fail-closed errors, not an empty clean scan.

And requires results/raw/ to exist.

Pattern literals below are written so this file does not flag itself: the
token/key regexes require long runs of token characters immediately after
the prefix, which the bracketed character classes in this source break up.
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_SUFFIXES = (".qcow2", ".iso", ".img", ".vdi", ".vmdk", ".pcap", ".pcapng")

# (pattern name, compiled regex). Built by concatenation where needed so the
# literal matched text never appears contiguously in this source file.
SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "private key block",
        re.compile(r"-----BEGIN " + r"(?:[A-Z0-9 ]* )?PRIVATE KEY-----"),
    ),
    ("GitHub token (ghp_)", re.compile("gh" + r"p_[A-Za-z0-9]{20,}")),
    ("GitHub token (gho_)", re.compile("gh" + r"o_[A-Za-z0-9]{20,}")),
    ("GitHub token (ghu_)", re.compile("gh" + r"u_[A-Za-z0-9]{20,}")),
    ("GitHub token (ghs_)", re.compile("gh" + r"s_[A-Za-z0-9]{20,}")),
    ("GitHub token (ghr_)", re.compile("gh" + r"r_[A-Za-z0-9]{20,}")),
    (
        "GitHub token (github_pat_)",
        re.compile("github" + r"_pat_[A-Za-z0-9_]{20,}"),
    ),
    ("AWS access key ID", re.compile("A" + r"(?:KIA|SIA)[0-9A-Z]{16}")),
    ("Slack token", re.compile("x" + r"ox[bapers]-[A-Za-z0-9-]{10,}")),
    ("Slack app token", re.compile("x" + r"app-[A-Za-z0-9-]{10,}")),
    ("JWT", re.compile("ey" + r"J[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}"
                       r"\.[A-Za-z0-9_-]{10,}")),
]


def forbidden_reason(path: str) -> str | None:
    """Return why a repo-relative path is forbidden, or None if allowed."""
    name = Path(path).name
    lower = name.lower()
    parts = [p for p in path.replace("\\", "/").split("/") if p not in ("", ".")]
    # Intentional KVM domain templates live only in infra/kvm/domain-*.xml.
    if (
        len(parts) == 3
        and parts[0].lower() == "infra"
        and parts[1].lower() == "kvm"
        and lower.startswith("domain-")
        and lower.endswith(".xml")
    ):
        return None
    # config.xml.bak / fw1-config.xml.bak share the stem before ".xml".
    stem = lower.split(".xml", 1)[0] if ".xml" in lower else ""
    if stem == "config" or stem.endswith(("-config", "-base")):
        return (
            "pfSense config backup (config.xml* / *-config.xml / "
            "*-base.xml) must never be committed (case-insensitive)"
        )
    if lower.endswith(FORBIDDEN_SUFFIXES):
        suffix = lower[lower.rfind(".") :]
        return f"disk/capture artefact ({suffix}) must not be committed"
    if lower in ("vault.yml", "vault.yaml"):
        return f"Ansible vault ({name}) must never be committed"
    if (
        lower == ".env"
        or lower.startswith((".env.", ".env-"))
        or lower.endswith(".env.local")
    ):
        return ".env / .env.* / *.env.local file must never be committed"
    return None


def find_secrets(text: str) -> list[str]:
    """Names of secret patterns found in text (one entry per pattern)."""
    found: list[str] = []
    for name, pattern in SECRET_PATTERNS:
        if pattern.search(text):
            found.append(name)
    return found


def scan_text(text: str, label: str) -> list[str]:
    return [f"{label}: contains {name}" for name in find_secrets(text)]


def decode_bytes(data: bytes) -> str:
    """Decode bytes leniently so scanning never skips a file on encoding.

    latin-1 never fails and preserves ASCII tokens; UTF-16 LE/BE decodings
    are added when NUL bytes suggest UTF-16 so encoded tokens still match.
    """
    parts = [data.decode("utf-8", errors="ignore"), data.decode("latin-1")]
    if b"\x00" in data:
        parts.append(data.decode("utf-16-le", errors="ignore"))
        parts.append(data.decode("utf-16-be", errors="ignore"))
    return "\n".join(parts)


def tracked_files(root: Path) -> list[str]:
    """Git-tracked files under root. Raises RuntimeError if git fails."""
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "ls-files"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise RuntimeError(f"git ls-files failed for {root}: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or "").strip() or f"exit {result.returncode}"
        raise RuntimeError(f"git ls-files failed for {root}: {detail}")
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def check_root(
    root: Path, tracked: list[str] | None = None
) -> list[str]:
    """Hygiene errors for root. `tracked` overrides `git ls-files` (tests)."""
    errors: list[str] = []
    if not (root / "results" / "raw").is_dir():
        errors.append("results/raw: directory missing")

    if tracked is None:
        try:
            files = tracked_files(root)
        except RuntimeError as exc:
            errors.append(f"cannot list tracked files (fail closed): {exc}")
            return errors
    else:
        files = tracked
    for relpath in files:
        reason = forbidden_reason(relpath)
        if reason:
            errors.append(f"{relpath}: forbidden tracked file ({reason})")
            continue
        path = root / relpath
        if not path.is_file():
            continue
        try:
            data = path.read_bytes()
        except OSError:
            errors.append(f"{relpath}: unreadable tracked file")
            continue
        errors.extend(scan_text(decode_bytes(data), relpath))
    return errors


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    root = Path(args[0]).resolve() if args else ROOT
    errors = check_root(root)
    if errors:
        print("check-hygiene: FAILED")
        for error in errors:
            print(f"  - {error}")
        return 1
    print("check-hygiene: OK (no forbidden tracked files or obvious secrets)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
