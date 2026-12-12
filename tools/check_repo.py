#!/usr/bin/env python3
"""Offline repository sanity checks (stdlib only, no downloads).

- KVM domain XML templates are well-formed.
- Experiments E01..E08 exist with both language files.
- Required top-level paths exist.
"""
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FAILURES: list[str] = []


def require(path: Path, label: str) -> None:
    if not path.exists():
        FAILURES.append(f"missing {label}: {path.relative_to(ROOT)}")


def main() -> int:
    for name in ("domain-fw1.xml", "domain-fw2.xml"):
        p = ROOT / "infra" / "kvm" / name
        require(p, "domain template")
        if p.exists():
            try:
                ET.parse(p)
            except ET.ParseError as e:
                FAILURES.append(f"malformed XML {p.relative_to(ROOT)}: {e}")

    for i in range(1, 9):
        exp = ROOT / "experiments" / f"E{i:02d}"
        require(exp / "README.en.md", f"E{i:02d} EN protocol")
        require(exp / "README.fr.md", f"E{i:02d} FR protocol")

    for rel in ("docs/en", "docs/fr", "infra/kvm", "infra/docker", "infra/ansible",
                "harness", "results/raw", "report", "tools"):
        require(ROOT / rel, "directory")

    if FAILURES:
        print("check-repo: FAILED")
        for f in FAILURES:
            print(f"  - {f}")
        return 1
    print("check-repo: OK (XML templates parse; E01-E08 present in EN+FR)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
