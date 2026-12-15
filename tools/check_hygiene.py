#!/usr/bin/env python3
"""Repository hygiene check over git-tracked files only (offline, stdlib).

Fails if any tracked file is forbidden:
  - pfSense config backups: any basename matching ``config.xml*``,
    ``*-config.xml`` or ``*-base.xml`` (case-insensitive), except the
    libvirt domain templates infra/kvm/domain-fw1.xml / domain-fw2.xml
  - disk/install artefacts: *.qcow2 *.iso *.img *.vdi *.vmdk
  - captures: *.pcap *.pcapng (hashes live in metadata.json instead)
  - vault.yml / vault.yaml, .env, .env.*, *.env.local (secrets)

Also scans tracked files for obvious secret patterns (private key blocks,
GitHub tokens, AWS access key IDs, Slack tokens, JWTs). Files are decoded
leniently (UTF-8 ignoring errors / latin-1, plus UTF-16 when NUL bytes are
present) so binary or UTF-16-encoded secrets are not silently skipped.

And requires results/raw/ to exist. ``tracked_files()`` fails closed: if
``git ls-files`` fails it raises RuntimeError instead of returning [], and
``check_root`` turns that into an error rather than passing silently.

Pattern literals below are constructed by concatenation so this file does
not flag itself: the token/key regexes require long runs of token
characters immediately after the prefix, which the bracketed character
classes in this source break up.
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_SUFFIXES = (".qcow2", ".iso", ".img", ".vdi", ".vmdk", ".pcap", ".pcapng")

ALLOWED_CONFIG_TEMPLATES = {
    "infra/kvm/domain-fw1.xml",
    "infra/kvm/domain-fw2.xml",
}

# (pattern name, compiled regex). Built by concatenation where needed so the
# literal matched text never appears contiguously in this source file.
SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "private key block",
        re.compile(r"-----BEGIN " + r"(?:[A-Z0-9 ]* )?PRIVATE KEY-----"),
    ),
    (
        "GitHub token (ghp_)",
        re.compile("gh" + r"p_[A-Za-z0-9]{20,}"),
    ),
    (
        "GitHub token (github_pat_)",
        re.compile("github" + r"_pat_[A-Za-z0-9_]{20,}"),
    ),
    (
        "GitHub OAuth token (gho_)",
        re.compile("gh" + r"o_[A-Za-z0-9]{20,}"),
    ),
    (
        "GitHub app token (ghu_)",
        re.compile("gh" + r"u_[A-Za-z0-9]{20,}"),
    ),
    (
        "GitHub server token (ghs_)",
        re.compile("gh" + r"s_[A-Za-z0-9]{20,}"),
    ),
    (
        "GitHub refresh token (ghr_)",
        re.compile("gh" + r"r_[A-Za-z0-9]{20,}"),
    ),
    (
        "AWS access key ID",
        re.compile("A" + r"(?:KIA|SIA)[0-9A-Z]{16}"),
    ),
    (
        "Slack token",
        re.compile("x" + r"ox[baprs]-[A-Za-z0-9-]{10,}"),
    ),
    (
        "JWT",
        re.compile("ey" + r"J[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}"
                   r"\.[A-Za-z0-9_-]{10,}"),
    ),
]


def forbidden_reason(path: str) -> str | None:
    """Return why a repo-relative path is forbidden, or None if allowed."""
    name = Path(path).name
    lower = name.lower()
    normalized = path.replace("\\", "/").lstrip("./")
    if normalized.lower() in ALLOWED_CONFIG_TEMPLATES:
        return None
    if (
        lower.startswith("config.xml")
        or lower.endswith("-config.xml")
        or lower.endswith("-base.xml")
    ):
        return (
            "pfSense config backup (config.xml* / *-config.xml / "
            "*-base.xml) must never be committed"
        )
    if lower.endswith(FORBIDDEN_SUFFIXES):
        suffix = lower[lower.rfind("."):]
        return f"disk/capture artefact ({suffix}) must not be committed"
    if lower in ("vault.yml", "vault.yaml"):
        return f"Ansible vault ({name}) must never be committed"
    if lower == ".env":
        return ".env file must never be committed"
    if lower.startswith(".env.") or lower.endswith(".env.local"):
        return ".env.* / *.env.local file must never be committed"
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
    """Decode file bytes leniently so secret scanning never skips a file.

    Primary decode is latin-1 (never fails, preserves ASCII token bytes);
    UTF-8 with errors ignored and, when NUL bytes suggest UTF-16, a UTF-16
    decode are appended so encoded tokens still match patterns.
    """
    parts = [
        data.decode("utf-8", errors="ignore"),
        data.decode("latin-1", errors="ignore"),
    ]
    if b"\x00" in data:
        try:
            parts.append(data.decode("utf-16", errors="ignore"))
        except (UnicodeDecodeError, ValueError):
            pass
    return "\n".join(parts)


def tracked_files(root: Path) -> list[str]:
    """Git-tracked files under root. Raises RuntimeError if git fails."""
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(
            f"git ls-files failed for {root}: {detail or 'exit ' + str(result.returncode)}"
        )
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def check_root(root: Path, tracked: list[str] | None = None) -> list[str]:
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
            evidence_note = "unreadable tracked file"
            errors.append(f"{relpath}: {evidence_note}")
            continue
        text = decode_bytes(data)
        errors.extend(scan_text(text, relpath))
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
