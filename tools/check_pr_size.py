#!/usr/bin/env python3
"""Enforce the per-PR changed-line limit (stdlib only, offline).

Usage:
  python3 tools/check_pr_size.py --base REF [--head REF] [--max INT]
  BASE_SHA=REF python3 tools/check_pr_size.py [--head REF] [--max INT]

Changed lines are additions + deletions from `git diff --numstat`
`--text --no-renames --no-ext-diff --no-textconv <base>...<head>`
(three-dot), with an empty attribute source so `.gitattributes`
cannot hide lines. All files count, including binary. Exit 1 over --max.
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOP_N = 10
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"  # ignore .gitattributes


def parse_numstat(output: str) -> list[tuple[int | None, str]]:
    """Parse numstat output; binary content yields (None, path) to recount."""
    entries: list[tuple[int | None, str]] = []
    for line in output.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t", 2)
        if len(parts) < 3:
            continue
        adds, dels, path = parts
        if adds == "-":
            entries.append((None, path))  # binary content: recount via patch
        else:
            entries.append((int(adds) + int(dels), path))
    return entries


def _patch_changed_lines(root: Path, base: str, head: str, path: str) -> int:
    """Count +/- patch lines for one path (binary content counted as text)."""
    result = subprocess.run(
        ["git", "-C", str(root), "diff", "--text", "--no-renames",
         "--no-ext-diff", "--no-textconv", f"{base}...{head}", "--", path],
        capture_output=True, check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"cannot diff '{base}...{head}' for {path!r}")
    changed = 0
    for line in result.stdout.splitlines():
        if line[:1] in (b"+", b"-") and not line.startswith((b"+++", b"---")):
            changed += 1
    return changed


def diff_entries(root: Path, base: str, head: str) -> list[tuple[int, str]]:
    """Return per-file changed lines for base...head, or raise RuntimeError."""
    env = {**os.environ, "GIT_ATTR_SOURCE": EMPTY_TREE}
    result = subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "diff",
            "--numstat",
            "--text", "--no-renames", "--no-ext-diff", "--no-textconv",
            f"{base}...{head}",
        ],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or "git diff failed"
        raise RuntimeError(f"cannot diff '{base}...{head}': {detail}")
    resolved: list[tuple[int, str]] = []
    for count, path in parse_numstat(result.stdout):
        if count is None:
            count = _patch_changed_lines(root, base, head, path)
        resolved.append((count, path))
    return resolved


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default=None, help="base ref (or env BASE_SHA)")
    parser.add_argument("--head", default="HEAD", help="head ref (default: HEAD)")
    parser.add_argument("--max", type=int, default=500, help="max changed lines")
    parser.add_argument(
        "--root", default=str(ROOT), help="repository root (default: repo root)"
    )
    args = parser.parse_args(argv)

    base = (args.base or os.environ.get("BASE_SHA") or "").strip()
    if not base:
        print("check-pr-size: FAILED (no base ref: pass --base REF or set BASE_SHA)")
        return 2
    if args.max < 0:
        print("check-pr-size: FAILED (--max must be >= 0)")
        return 2

    try:
        entries = diff_entries(Path(args.root), base, args.head)
    except RuntimeError as error:
        print(f"check-pr-size: FAILED ({error})")
        return 1

    total = sum(count for count, _path in entries)
    summary = f"({total}/{args.max} changed lines across {len(entries)} files)"
    if total > args.max:
        print(f"check-pr-size: FAILED {summary}")
        print("Top offending files (changed lines):")
        for count, path in sorted(entries, key=lambda e: (-e[0], e[1]))[:TOP_N]:
            print(f"  - {path}: {count}")
        return 1
    print(f"check-pr-size: OK {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
