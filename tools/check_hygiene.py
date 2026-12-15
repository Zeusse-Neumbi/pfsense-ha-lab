#!/usr/bin/env python3
"""Repository hygiene check over git-tracked files only (offline, stdlib).

Fails if any tracked file is forbidden:
  - any config.xml / config.xml.* (pfSense config backups)
  - disk/install artefacts: *.qcow2 *.iso *.img *.vdi *.vmdk
  - captures: *.pcap *.pcapng (hashes live in metadata.json instead)
  - vault.yml, .env, *.env.local (secrets)

Also scans tracked text files for obvious secret patterns:
  - private key blocks
  - GitHub classic personal access tokens (ghp_ prefix)
  - AWS access key IDs (AKIA pattern)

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
    (
        "GitHub token (ghp_)",
        re.compile("gh" + r"p_[A-Za-z0-9]{20,}"),
    ),
    (
        "AWS access key ID",
        re.compile("AK" + r"IA[0-9A-Z]{16}"),
    ),
]


def forbidden_reason(path: str) -> str | None:
    """Return why a repo-relative path is forbidden, or None if allowed."""
    name = Path(path).name
    lower = name.lower()
    if name == "config.xml" or name.startswith("config.xml."):
        return "pfSense config backup (config.xml*) must never be committed"
    if lower.endswith(FORBIDDEN_SUFFIXES):
        suffix = lower[lower.rfind(".") :]
        return f"disk/capture artefact ({suffix}) must not be committed"
    if name == "vault.yml":
        return "Ansible vault (vault.yml) must never be committed"
    if name == ".env":
        return ".env file must never be committed"
    if lower.endswith(".env.local"):
        return "*.env.local file must never be committed"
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


def tracked_files(root: Path) -> list[str]:
    """Git-tracked files under root ([] outside a repo / on git failure)."""
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def check_root(
    root: Path, tracked: list[str] | None = None
) -> list[str]:
    """Hygiene errors for root. `tracked` overrides `git ls-files` (tests)."""
    errors: list[str] = []
    if not (root / "results" / "raw").is_dir():
        errors.append("results/raw: directory missing")

    files = tracked_files(root) if tracked is None else tracked
    for relpath in files:
        reason = forbidden_reason(relpath)
        if reason:
            errors.append(f"{relpath}: forbidden tracked file ({reason})")
            continue
        path = root / relpath
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue  # binary / unreadable: filename rules above still apply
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
