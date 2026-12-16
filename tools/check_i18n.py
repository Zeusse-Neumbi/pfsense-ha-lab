#!/usr/bin/env python3
"""Bilingual pairing check (offline, stdlib only, no downloads).

Rules:
  - docs/en/**/*.md  <-> docs/fr/**/*.md   (same relative path)
  - experiments/E0X/README.en.md <-> README.fr.md (both required if dir exists)
  - report/main.en.md <-> main.fr.md, results/README.en.md <-> README.fr.md
  - infra/**/README.en.md <-> README.fr.md (recursive, any depth;
    hidden path components such as .git are skipped)
  - README.md <-> README.fr.md (repo root)
  - CONTRIBUTING.en.md <-> CONTRIBUTING.fr.md (repo root)
  - Required single pairs must exist: deleting both twins fails.
Exit 1 and list every orphan.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FAILURES: list[str] = []

REQUIRED_PAIRS: tuple[tuple[str, str], ...] = (
    ("README.md", "README.fr.md"),
    ("CONTRIBUTING.en.md", "CONTRIBUTING.fr.md"),
    ("report/main.en.md", "report/main.fr.md"),
    ("results/README.en.md", "results/README.fr.md"),
)


def _rel(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def pair(
    en: Path,
    fr: Path,
    label: str,
    required: bool = False,
    root: Path = ROOT,
    failures: list[str] | None = None,
) -> None:
    out = FAILURES if failures is None else failures
    if not en.exists() and not fr.exists():
        if required:
            out.append(
                f"{label}: missing required pair (both twins absent): "
                f"{_rel(en, root)} / {_rel(fr, root)}"
            )
        return
    if en.exists() and not fr.exists():
        out.append(f"{label}: missing FR twin for {_rel(en, root)}")
    if fr.exists() and not en.exists():
        out.append(f"{label}: missing EN twin for {_rel(fr, root)}")


def _md_files(base: Path) -> set[Path]:
    return {p.relative_to(base) for p in base.rglob("*.md")} if base.is_dir() else set()


def check_root(root: Path) -> list[str]:
    """Pairing errors for a repository root (pure; no module globals)."""
    failures: list[str] = []

    def add(en: Path, fr: Path, label: str, required: bool = False) -> None:
        pair(en, fr, label, root=root, required=required, failures=failures)

    en_root, fr_root = root / "docs" / "en", root / "docs" / "fr"
    en_files, fr_files = _md_files(en_root), _md_files(fr_root)
    for rel in sorted(en_files - fr_files):
        failures.append(f"docs: missing FR twin for docs/en/{rel.as_posix()}")
    for rel in sorted(fr_files - en_files):
        failures.append(f"docs: missing EN twin for docs/fr/{rel.as_posix()}")

    exp_root = root / "experiments"
    if exp_root.is_dir():
        for exp in sorted(exp_root.glob("E0*")):
            if exp.is_dir():
                add(exp / "README.en.md", exp / "README.fr.md",
                    f"experiments/{exp.name}", required=True)

    for en_rel, fr_rel in REQUIRED_PAIRS:
        label = en_rel.split("/")[0] if "/" in en_rel else "root"
        add(root / en_rel, root / fr_rel, label, required=True)

    infra = root / "infra"
    if infra.is_dir():
        dirs: set[Path] = set()
        for name in ("README.en.md", "README.fr.md"):
            for path in infra.rglob(name):
                rel = path.relative_to(infra)
                if any(part.startswith(".") for part in rel.parts):
                    continue
                dirs.add(path.parent)
        for directory in sorted(dirs, key=lambda p: _rel(p, root)):
            add(directory / "README.en.md", directory / "README.fr.md",
                f"infra/{_rel(directory, infra)}")

    return failures


def main() -> int:
    FAILURES.clear()
    FAILURES.extend(check_root(ROOT))
    if FAILURES:
        print("check-i18n: FAILED")
        for failure in FAILURES:
            print(f"  - {failure}")
        return 1
    count = len(_md_files(ROOT / "docs" / "en"))
    print(f"check-i18n: OK ({count} docs pairs + "
          "experiments/report/infra/root/contributing)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
