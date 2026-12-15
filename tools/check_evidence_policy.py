#!/usr/bin/env python3
"""Append-only enforcement for results/raw/ using git diff.

Usage:
  python3 tools/check_evidence_policy.py [--root DIR] [BASE_REF]
  EVIDENCE_BASE_REF=<ref> python3 tools/check_evidence_policy.py [--root DIR]

BASE_REF (argument wins over the env var) is compared against the working
tree with `git diff --name-status --find-renames <BASE_REF> -- results/raw/`.
In CI the checkout is clean, so the worktree equals HEAD and the diff is
exactly the committed change set.

Rules:
  - any deletion, modification, typechange or rename of a path that existed
    at BASE_REF under results/raw/ fails;
  - additions are allowed only inside a *new* run directory
    results/raw/<run-id>/ (a run-id that did not exist at BASE_REF), and
    every new run directory that gains files must include a schema-valid
    metadata.json (validated with tools/check_evidence.py);
  - pcaps are gitignored and are NOT required to exist in git: only their
    hashes (recorded in metadata.json artifacts) need to be present.

With no base ref, an all-zero SHA (first push), or an unresolvable ref, the
check prints a skip notice and exits 0 (initial-repo / no-base case).
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_evidence  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ZERO_SHA = "0" * 40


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


def base_run_ids(root: Path, base_ref: str) -> set[str]:
    """Run directory names present under results/raw/ at base_ref."""
    result = _git(root, "ls-tree", "-r", "--name-only", base_ref, "--", "results/raw/")
    if result.returncode != 0:
        return set()
    runs: set[str] = set()
    for line in result.stdout.splitlines():
        run_id = run_id_of(line.strip())
        if run_id:
            runs.add(run_id)
    return runs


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
        if code == "D":
            errors.append(f"deletion of existing evidence is forbidden: {path}")
        elif code in ("M", "T"):
            errors.append(f"modification of existing evidence is forbidden: {path}")
        elif code == "R":
            errors.append(
                f"rename of existing evidence is forbidden: {path} -> {new_path}"
            )
        elif code in ("A", "C"):
            run_id = run_id_of(path)
            if run_id is None:
                errors.append(
                    "additions under results/raw/ are allowed only inside a "
                    f"new run directory results/raw/<run-id>/: {path}"
                )
            elif run_id in existing_runs:
                errors.append(
                    f"addition into existing run directory is forbidden: {path} "
                    f"(run {run_id} already existed at the base ref; "
                    "supersede it with a new run-id)"
                )
            elif not check_evidence.RUN_ID_RE.match(run_id):
                errors.append(
                    f"invalid run-id directory {run_id!r}: {path} "
                    "(expected e.g. 20261212T120000Z-e03-r01)"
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
    for _status, path, _new_path in changes:
        run_id = run_id_of(path)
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


def check_root(root: Path, base_ref: str) -> list[str]:
    """Run the policy for root against base_ref. Returns a list of errors."""
    diff = _git(
        root,
        "diff",
        "--name-status",
        "-z",
        "--find-renames",
        base_ref,
        "--",
        "results/raw/",
    )
    if diff.returncode != 0:
        # Callers resolve/verify the ref first; a diff failure here is a
        # real error rather than a skip.
        return [f"git diff against {base_ref!r} failed: {diff.stderr.strip()}"]
    changes = parse_name_status_z(diff.stdout)
    existing_runs = base_run_ids(root, base_ref)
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
        "base_ref",
        nargs="?",
        default=None,
        help="base git ref to diff against (or set EVIDENCE_BASE_REF)",
    )
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()

    base_ref = resolve_base_ref(root, args.base_ref)
    if base_ref is None:
        print(
            "check-evidence-policy: SKIP (no usable base ref; pass a base ref "
            "argument or set EVIDENCE_BASE_REF)"
        )
        return 0

    errors = check_root(root, base_ref)
    if errors:
        print("check-evidence-policy: FAILED")
        for error in errors:
            print(f"  - {error}")
        return 1
    print(f"check-evidence-policy: OK (append-only vs {base_ref[:12]}...)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
