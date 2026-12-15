#!/usr/bin/env python3
"""Bilingual pairing check (offline, stdlib only, no downloads).

Rules:
  - docs/en/**/*.md  <-> docs/fr/**/*.md   (same relative path)
  - experiments/E0X/README.en.md <-> README.fr.md
  - report/main.en.md <-> main.fr.md, results/README.en.md <-> README.fr.md
  - infra/**/README.en.md <-> README.fr.md (recursive, any depth)
  - README.md <-> README.fr.md (repo root)
  - CONTRIBUTING.en.md <-> CONTRIBUTING.fr.md (repo root)
  - required pairs must exist (deleting both twins fails):
    README.md/README.fr.md, report/main.en.md/main.fr.md,
    results/README.en.md/README.fr.md, CONTRIBUTING.en.md/CONTRIBUTING.fr.md
Exit 1 and list every orphan.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FAILURES: list[str] = []

REQUIRED_PAIRS: tuple[tuple[str, str], ...] = (
    ("README.md", "README.fr.md"),
    ("report/main.en.md", "report/main.fr.md"),
    ("results/README.en.md", "results/README.fr.md"),
    ("CONTRIBUTING.en.md", "CONTRIBUTING.fr.md"),
)


def _rel(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def pair(en: Path, fr: Path, label: str, required: bool = False) -> None:
    """Append failures to the module-level FAILURES list for a pair."""
    root = ROOT
    if not en.exists() and not fr.exists():
        if required:
            FAILURES.append(
                f"{label}: missing required pair (both twins absent): "
                f"{_rel(en, root)} / {_rel(fr, root)}"
            )
        return
    if en.exists() and not fr.exists():
        FAILURES.append(f"{label}: missing FR twin for {_rel(en, root)}")
    if fr.exists() and not en.exists():
        FAILURES.append(f"{label}: missing EN twin for {_rel(fr, root)}")


def check_root(root: Path) -> list[str]:
    """Pairing errors for a repository root (pure; does not use globals)."""
    failures: list[str] = []

    def check_pair(en: Path, fr: Path, label: str, required: bool = False) -> None:
        if not en.exists() and not fr.exists():
            if required:
                failures.append(
                    f"{label}: missing required pair (both twins absent): "
                    f"{_rel(en, root)} / {_rel(fr, root)}"
                )
            return
        if en.exists() and not fr.exists():
            failures.append(f"{label}: missing FR twin for {_rel(en, root)}")
        if fr.exists() and not en.exists():
            failures.append(f"{label}: missing EN twin for {_rel(fr, root)}")

    # docs/ tree
    en_root, fr_root = root / "docs" / "en", root / "docs" / "fr"
    en_files = (
        {p.relative_to(en_root) for p in en_root.rglob("*.md")}
        if en_root.is_dir()
        else set()
    )
    fr_files = (
        {p.relative_to(fr_root) for p in fr_root.rglob("*.md")}
        if fr_root.is_dir()
        else set()
    )
    for rel in sorted(en_files - fr_files):
        failures.append(f"docs: missing FR twin for docs/en/{rel.as_posix()}")
    for rel in sorted(fr_files - en_files):
        failures.append(f"docs: missing EN twin for docs/fr/{rel.as_posix()}")

    # experiments
    experiments_root = root / "experiments"
    if experiments_root.is_dir():
        for exp in sorted(experiments_root.glob("E0*")):
            if exp.is_dir():
                check_pair(
                    exp / "README.en.md", exp / "README.fr.md", f"experiments/{exp.name}"
                )

    # single-file pairs
    check_pair(root / "report" / "main.en.md", root / "report" / "main.fr.md", "report")
    check_pair(
        root / "results" / "README.en.md",
        root / "results" / "README.fr.md",
        "results",
    )
    check_pair(root / "README.md", root / "README.fr.md", "root")
    check_pair(
        root / "CONTRIBUTING.en.md",
        root / "CONTRIBUTING.fr.md",
        "contributing",
    )

    # infra/**/README.{en,fr}.md, recursively at any depth
    infra_root = root / "infra"
    if infra_root.is_dir():
        en_dirs = {p.parent for p in infra_root.rglob("README.en.md")}
        fr_dirs = {p.parent for p in infra_root.rglob("README.fr.md")}
        for directory in sorted(en_dirs | fr_dirs, key=lambda p: _rel(p, root)):
            check_pair(
                directory / "README.en.md",
                directory / "README.fr.md",
                f"infra/{_rel(directory, infra_root)}",
            )

    # required pairs must exist at all (deleting both twins fails)
    for en_rel, fr_rel in REQUIRED_PAIRS:
        if not (root / en_rel).exists() and not (root / fr_rel).exists():
            label = en_rel.split("/")[0] if "/" in en_rel else "root"
            failures.append(
                f"{label}: missing required pair (both twins absent): "
                f"{en_rel} / {fr_rel}"
            )

    return failures


def main() -> int:
    FAILURES.clear()
    failures = check_root(ROOT)
    FAILURES.extend(failures)
    if FAILURES:
        print("check-i18n: FAILED")
        for f in FAILURES:
            print(f"  - {f}")
        return 1
    docs_en = ROOT / "docs" / "en"
    docs_count = (
        len(list(docs_en.rglob("*.md"))) if docs_en.is_dir() else 0
    )
    print(
        f"check-i18n: OK ({docs_count} docs pairs + "
        "experiments/report/infra/root/contributing)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
