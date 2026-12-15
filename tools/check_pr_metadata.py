#!/usr/bin/env python3
"""Validate pull-request metadata (title + body) for CI (stdlib only).

Reads PR_TITLE and PR_BODY from the environment (the pr-policy CI job sets
them from github.event.pull_request). Rules:

  - title matches the conventional-commit pattern
    ^(feat|fix|docs|chore|test|refactor|ci|build|experiment)(\\(...\\))?: .+
  - body contains a linked-issue reference (Closes|Fixes|Resolves|Refs) #N
  - body contains '## Summary' and '## Verification' section headings

Exit 1 with actionable errors, 0 when valid.
"""
import os
import re
import sys

TITLE_RE = re.compile(
    r"^(feat|fix|docs|chore|test|refactor|ci|build|experiment)"
    r"(\([a-z0-9/_-]+\))?: .+"
)
LINKED_ISSUE_RE = re.compile(r"\b(Closes|Fixes|Resolves|Refs) #\d+\b")

TITLE_HINT = (
    "use a conventional title, e.g. "
    "'feat(harness): add steady-state gate' or 'fix: quote tap path'"
)
LINK_HINT = "add a line such as 'Closes #12' (or 'Refs #12') in ## Linked issue"
SUMMARY_HINT = "add a '## Summary' section describing what changes and why"
VERIFICATION_HINT = (
    "add a '## Verification' section listing the exact commands run "
    "(e.g. 'make check') and their results"
)


def has_section(body: str, heading: str) -> bool:
    return re.search(rf"^## {re.escape(heading)}\s*$", body, flags=re.MULTILINE) is not None


def validate(title: str | None, body: str | None) -> list[str]:
    """Return actionable errors for a PR title/body pair ([] = valid)."""
    errors: list[str] = []
    title = (title or "").strip()
    body = body or ""

    if not title:
        errors.append(f"PR_TITLE is empty or unset: {TITLE_HINT}")
    elif not TITLE_RE.match(title):
        errors.append(f"PR_TITLE {title!r} is not a conventional title: {TITLE_HINT}")

    if not body.strip():
        errors.append(f"PR_BODY is empty or unset: {LINK_HINT}")
        return errors

    if not LINKED_ISSUE_RE.search(body):
        errors.append(f"PR_BODY has no linked issue: {LINK_HINT}")
    if not has_section(body, "Summary"):
        errors.append(f"PR_BODY is missing its section: {SUMMARY_HINT}")
    if not has_section(body, "Verification"):
        errors.append(f"PR_BODY is missing its section: {VERIFICATION_HINT}")
    return errors


def main(argv: list[str] | None = None) -> int:
    errors = validate(os.environ.get("PR_TITLE"), os.environ.get("PR_BODY"))
    if errors:
        print("check-pr-metadata: FAILED")
        for error in errors:
            print(f"  - {error}")
        return 1
    print("check-pr-metadata: OK (conventional title, linked issue, sections present)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
