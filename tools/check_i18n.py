#!/usr/bin/env python3
"""Bilingual pairing check (offline, stdlib only, no downloads).

Rules:
  - docs/en/**/*.md  <-> docs/fr/**/*.md   (same relative path)
  - experiments/E0X/README.en.md <-> README.fr.md
  - report/main.en.md <-> main.fr.md, results/README.en.md <-> README.fr.md
  - infra/*/README.en.md <-> README.fr.md
  - README.md <-> README.fr.md (repo root)
  - CONTRIBUTING.en.md <-> CONTRIBUTING.fr.md (repo root)
Exit 1 and list every orphan.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FAILURES: list[str] = []


def pair(en: Path, fr: Path, label: str) -> None:
    if en.exists() and not fr.exists():
        FAILURES.append(f"{label}: missing FR twin for {en.relative_to(ROOT)}")
    if fr.exists() and not en.exists():
        FAILURES.append(f"{label}: missing EN twin for {fr.relative_to(ROOT)}")


def main() -> int:
    # docs/ tree
    en_root, fr_root = ROOT / "docs" / "en", ROOT / "docs" / "fr"
    en_files = {p.relative_to(en_root) for p in en_root.rglob("*.md")}
    fr_files = {p.relative_to(fr_root) for p in fr_root.rglob("*.md")}
    for rel in sorted(en_files - fr_files):
        FAILURES.append(f"docs: missing FR twin for docs/en/{rel}")
    for rel in sorted(fr_files - en_files):
        FAILURES.append(f"docs: missing EN twin for docs/fr/{rel}")

    # experiments
    for exp in sorted((ROOT / "experiments").glob("E0*")):
        pair(exp / "README.en.md", exp / "README.fr.md", f"experiments/{exp.name}")

    # single-file pairs
    pair(ROOT / "report" / "main.en.md", ROOT / "report" / "main.fr.md", "report")
    pair(ROOT / "results" / "README.en.md", ROOT / "results" / "README.fr.md", "results")
    pair(ROOT / "README.md", ROOT / "README.fr.md", "root")
    pair(
        ROOT / "CONTRIBUTING.en.md",
        ROOT / "CONTRIBUTING.fr.md",
        "contributing",
    )
    for infra in sorted((ROOT / "infra").glob("*")):
        if infra.is_dir():
            pair(infra / "README.en.md", infra / "README.fr.md", f"infra/{infra.name}")

    if FAILURES:
        print("check-i18n: FAILED")
        for f in FAILURES:
            print(f"  - {f}")
        return 1
    print(
        f"check-i18n: OK ({len(en_files)} docs pairs + "
        "experiments/report/infra/root/contributing)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
