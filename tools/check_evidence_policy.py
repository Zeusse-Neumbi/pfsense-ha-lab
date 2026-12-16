#!/usr/bin/env python3
"""Append-only enforcement for results/raw/ using git diff.

Usage:
  python3 tools/check_evidence_policy.py [--root DIR] [--strict]
      [--merge-base] [BASE_REF]
  EVIDENCE_BASE_REF=<ref> EVIDENCE_REQUIRE_BASE=1 \
      python3 tools/check_evidence_policy.py [--root DIR]

BASE_REF (argument wins over the env var) is compared against the working
tree with `git diff --name-status -z --find-renames --find-copies <BASE_REF>
-- results/raw/`. In CI the checkout is clean, so the worktree equals HEAD
and the diff is exactly the committed change set. With --merge-base (pull
requests) BASE_REF is first resolved through `git merge-base BASE_REF HEAD`
(three-dot semantics), so runs added on the base branch after the PR
branched off are not seen as deletions; without it (pushes) the two-dot
diff against BASE_REF is used.

Rules:
  - any deletion, modification, typechange or rename/copy *from* a path
    that existed at the (effective) base under results/raw/ fails; copies
    and renames are judged by their destination path;
  - additions are allowed only inside a *new* run directory
    results/raw/<run-id>/ (a run-id that did not exist at the base), and
    every new run directory that gains files must include a schema-valid
    metadata.json (validated with tools/check_evidence.py);
  - .gitkeep files under results/raw/ may be added or updated at any time;
  - pcaps are gitignored and are NOT required to exist in git: only their
    hashes (recorded in metadata.json artifacts) need to be present.

With no base ref or an all-zero SHA (first push) the check prints a skip
notice and exits 0. In strict mode (--strict or EVIDENCE_REQUIRE_BASE=1,
always used by CI) a non-zero base ref that cannot be resolved, or a
`git ls-tree` failure, fails closed instead of skipping.
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_evidence

ROOT = Path(__file__).resolve().parent.parent
ZERO_SHA = "0" * 40
_TRUTHY = {"1", "true", "yes", "on"}


def _env_truthy(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in _TRUTHY


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def parse_name_status_z(output: str) -> list[tuple[str, str, str | None]]:
    """Parse `git diff --name-status -z` output.

    Returns (status, path, new_path) tuples; new_path is set only for
    rename/copy entries (status Rnnn/Cnnn), where it holds the destination.
    """
    tokens = output.split("\0")
    changes: list[tuple[str, str, str | None]] = []
    i = 0
    while i < len(tokens):
        status = tokens[i]
        i += 1
        if not status:
            continue
        if i >= len(tokens):
            break
        path = tokens[i]
        i += 1
        if status[0] in ("R", "C"):
            new_path = tokens[i] if i < len(tokens) else ""
            i += 1
            changes.append((status, path, new_path))
        else:
            changes.append((status, path, None))
    return changes


def run_id_of(path: str) -> str | None:
    """Extract the run-id from a results/raw/<run-id>/<file> path, else None.

    A path directly under results/raw/ (e.g. results/raw/.gitkeep or a stray
    file) has no run-id component and returns None.
    """
    parts = Path(path).parts
    if len(parts) >= 4 and parts[0] == "results" and parts[1] == "raw":
        return parts[2]
    return None


def is_under_raw(path: str) -> bool:
    parts = Path(path).parts
    return len(parts) >= 3 and parts[0] == "results" and parts[1] == "raw"


def _is_gitkeep(path: str) -> bool:
    return is_under_raw(path) and Path(path).name == ".gitkeep"


def base_run_ids(root: Path, base_ref: str, strict: bool = False) -> set[str]:
    """Run names under results/raw/ at base_ref; strict raises on ls-tree failure."""
    result = _git(root, "ls-tree", "-r", "--name-only", base_ref, "--", "results/raw/")
    if result.returncode != 0:
        if strict:
            raise RuntimeError(
                f"git ls-tree against {base_ref!r} failed: {result.stderr.strip()}"
            )
        return set()
    runs: set[str] = set()
    for line in result.stdout.splitlines():
        run_id = run_id_of(line.strip())
        if run_id:
            runs.add(run_id)
    return runs


def _added_destination(status: str, path: str, new_path: str | None) -> str | None:
    """Destination for an addition-like change (new_path for C/outside-R)."""
    code = status[0]
    if code == "A":
        return path
    if code == "C" or (code == "R" and not is_under_raw(path)):
        return new_path or path
    return None


def evaluate_changes(
    changes: list[tuple[str, str, str | None]],
    existing_runs: set[str],
    new_run_metadata_errors: dict[str, list[str]],
) -> list[str]:
    """Pure policy logic over a parsed diff. Returns a list of errors.

    new_run_metadata_errors maps a new run-id to the schema errors of its
    metadata.json (empty list = valid). A new run with additions but no
    entry in this mapping is reported as missing/invalid metadata.
    """
    errors: list[str] = []
    touched_new_runs: set[str] = set()

    for status, path, new_path in changes:
        code = status[0]
        dest = _added_destination(status, path, new_path)
        if code in ("A", "M", "T") and _is_gitkeep(path):
            continue
        if dest is not None and _is_gitkeep(dest):
            continue
        if code == "D":
            errors.append(f"deletion of existing evidence is forbidden: {path}")
        elif code in ("M", "T"):
            errors.append(f"modification of existing evidence is forbidden: {path}")
        elif code == "R" and is_under_raw(path):
            errors.append(
                f"rename of existing evidence is forbidden: {path} -> {new_path}"
            )
        elif dest is not None:
            run_id = run_id_of(dest)
            if run_id is None:
                errors.append(
                    "additions under results/raw/ are allowed only inside a "
                    f"new run directory results/raw/<run-id>/: {dest}"
                )
            elif run_id in existing_runs:
                errors.append(
                    f"addition into existing run directory is forbidden: {dest} "
                    f"(run {run_id} already existed at the base ref; "
                    "supersede it with a new run-id)"
                )
            elif not check_evidence.RUN_ID_RE.match(run_id):
                errors.append(
                    f"invalid run-id directory {run_id!r}: {dest} "
                    "(expected e.g. 20261212T120000Z-e03-r01 or "
                    "20261212T120000Z-m2-r01)"
                )
            else:
                touched_new_runs.add(run_id)
        else:
            errors.append(f"unrecognised git status {status!r} for {path}")

    for run_id in sorted(touched_new_runs):
        metadata_errors = new_run_metadata_errors.get(run_id)
        if metadata_errors is None:
            errors.append(
                f"new run {run_id} must include a metadata.json"
            )
        else:
            for message in metadata_errors:
                errors.append(f"new run {run_id}: {message}")
    return errors


def _new_run_metadata_errors(
    root: Path, changes: list[tuple[str, str, str | None]], existing_runs: set[str]
) -> dict[str, list[str]]:
    """Schema-validate metadata.json for every touched new run directory."""
    result: dict[str, list[str]] = {}
    for status, path, new_path in changes:
        dest = _added_destination(status, path, new_path)
        candidate = dest if dest is not None else path
        if _is_gitkeep(candidate):
            continue
        run_id = run_id_of(candidate)
        if not run_id or run_id in existing_runs or run_id in result:
            continue
        if not check_evidence.RUN_ID_RE.match(run_id):
            continue
        metadata = root / "results" / "raw" / run_id / "metadata.json"
        if not metadata.is_file():
            result[run_id] = [f"missing metadata.json (expected {metadata})"]
        else:
            result[run_id] = check_evidence.validate_metadata_file(
                metadata, run_dir_name=run_id
            )
    return result


def resolve_merge_base(root: Path, base_ref: str, head_ref: str = "HEAD") -> str | None:
    """Return `git merge-base base_ref head_ref`, or None on failure."""
    result = _git(root, "merge-base", base_ref, head_ref)
    merged = result.stdout.strip() if result.returncode == 0 else ""
    return merged or None


def check_root(
    root: Path,
    base_ref: str,
    strict: bool = False,
    use_merge_base: bool = False,
    head_ref: str = "HEAD",
    merge_base: bool = False,
) -> list[str]:
    """Run the policy for root against base_ref. Returns a list of errors.

    With use_merge_base (alias merge_base), base_ref is resolved to its
    merge-base with head_ref first (three-dot PR semantics); otherwise
    the two-dot diff against base_ref is used. In strict mode a
    merge-base or ls-tree failure is reported as an error (fail closed).
    """
    effective_base = base_ref
    if use_merge_base or merge_base:
        merged = resolve_merge_base(root, base_ref, head_ref)
        if merged is None:
            return [
                f"git merge-base {base_ref!r} {head_ref!r} failed "
                "(cannot resolve the three-dot base)"
            ]
        effective_base = merged
    diff = _git(
        root,
        "diff",
        "--name-status",
        "-z",
        "--find-renames",
        "--find-copies",
        effective_base,
        "--",
        "results/raw/",
    )
    if diff.returncode != 0:
        # Callers resolve/verify the ref first; a diff failure here is a
        # real error rather than a skip.
        return [f"git diff against {effective_base!r} failed: {diff.stderr.strip()}"]
    changes = parse_name_status_z(diff.stdout)
    try:
        existing_runs = base_run_ids(root, effective_base, strict=strict)
    except RuntimeError as exc:
        return [str(exc)]
    metadata_errors = _new_run_metadata_errors(root, changes, existing_runs)
    return evaluate_changes(changes, existing_runs, metadata_errors)


def resolve_base_ref(root: Path, explicit: str | None) -> str | None:
    """Return a verified base commit, or None when the check should skip."""
    candidate = explicit or os.environ.get("EVIDENCE_BASE_REF") or ""
    candidate = candidate.strip()
    if not candidate or set(candidate) == {"0"}:
        return None
    result = _git(root, "rev-parse", "--verify", "--quiet", f"{candidate}^{{commit}}")
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root",
        default=str(ROOT),
        help="repository root (default: parent of tools/)",
    )
    parser.add_argument(
        "--strict",
        "--require-base",
        action="store_true",
        help="fail closed on an unresolvable non-zero base or ls-tree "
        "failure (also via EVIDENCE_REQUIRE_BASE=1)",
    )
    parser.add_argument(
        "--merge-base",
        "--merge_base",
        action="store_true",
        help="diff from git merge-base BASE HEAD (three-dot, for PRs)",
    )
    parser.add_argument(
        "base_ref",
        nargs="?",
        default=None,
        help="base git ref to diff against (or set EVIDENCE_BASE_REF)",
    )
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    strict = bool(
        args.strict
        or _env_truthy("EVIDENCE_REQUIRE_BASE")
        or _env_truthy("EVIDENCE_STRICT")
    )
    use_merge_base = bool(args.merge_base or _env_truthy("EVIDENCE_MERGE_BASE"))

    base_ref = resolve_base_ref(root, args.base_ref)
    if base_ref is None:
        candidate = (args.base_ref or os.environ.get("EVIDENCE_BASE_REF") or "").strip()
        if strict and candidate and set(candidate) != {"0"}:
            print("check-evidence-policy: FAILED")
            print(
                f"  - strict mode: base ref {candidate!r} is not resolvable "
                "(fail closed; refusing to skip the append-only check)"
            )
            return 1
        print(
            "check-evidence-policy: SKIP (no usable base ref; pass a base ref "
            "argument or set EVIDENCE_BASE_REF)"
        )
        return 0

    errors = check_root(
        root, base_ref, strict=strict, use_merge_base=use_merge_base
    )
    if errors:
        print("check-evidence-policy: FAILED")
        for error in errors:
            print(f"  - {error}")
        return 1
    print(f"check-evidence-policy: OK (append-only vs {base_ref[:12]}...)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
