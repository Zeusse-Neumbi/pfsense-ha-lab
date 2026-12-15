#!/usr/bin/env python3
"""Validate pull-request metadata (title + body) for CI (stdlib only).

Reads PR_TITLE and PR_BODY from the environment (the pr-policy CI job sets
them from github.event.pull_request). Rules:

  - title matches the conventional-commit pattern with a type from
    feat|fix|docs|chore|test|refactor|ci|build|experiment|perf|style|revert
  - body contains a linked-issue reference (Closes|Fixes|Resolves|Refs #N,
    case-insensitive) *inside* the `## Linked issue` section
  - body contains '## Summary' and '## Verification' sections whose bodies
    are non-empty outside HTML comments and code fences

Headings or issue lines that only appear inside HTML comments or fenced
code blocks do not count. Exit 1 with actionable errors, 0 when valid.
"""
import os
import re
import sys

CONVENTIONAL_TYPES = (
    "feat",
    "fix",
    "docs",
    "chore",
    "test",
    "refactor",
    "ci",
    "build",
    "experiment",
    "perf",
    "style",
    "revert",
)

TITLE_RE = re.compile(
    r"^(" + "|".join(CONVENTIONAL_TYPES) + r")"
    r"(\([a-z0-9/_-]+\))?: .+"
)
LINKED_ISSUE_RE = re.compile(r"\b(Closes|Fixes|Resolves|Refs)\s+#\d+\b", re.IGNORECASE)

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

_COMMENT_RE = re.compile(r"<!--.*?(?:-->|$)", re.DOTALL)
_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$")


def strip_comments(body: str) -> str:
    """Remove HTML comments (multi-line, or unterminated to end of body)."""
    return _COMMENT_RE.sub("", body)


def mask_code_fences(body: str) -> str:
    """Blank out fenced code blocks (``` or ~~~), preserving line count."""
    lines = body.splitlines()
    masked: list[str] = []
    fence: str | None = None
    for line in lines:
        stripped = line.lstrip()
        marker = None
        if stripped.startswith("```"):
            marker = "`"
        elif stripped.startswith("~~~"):
            marker = "~"
        if fence is None:
            if marker is not None:
                fence = marker
                masked.append("")
            else:
                masked.append(line)
        else:
            masked.append("")
            if marker == fence:
                fence = None
    return "\n".join(masked)


def visible_body(body: str) -> str:
    """Body with HTML comments removed and code fences masked out."""
    return mask_code_fences(strip_comments(body or ""))


def section_body(body: str, heading: str) -> str | None:
    """Text under `## heading` (visible markdown only), or None if absent."""
    visible = visible_body(body)
    wanted = heading.strip().lower()
    current: str | None = None
    collected: list[str] = []
    found = False
    for line in visible.splitlines():
        match = _HEADING_RE.match(line)
        if match:
            if current == wanted:
                break
            current = match.group(1).strip().lower()
            if current == wanted:
                found = True
            continue
        if current == wanted:
            collected.append(line)
    if current == wanted:
        found = True
    return "\n".join(collected) if found else None


def has_section(body: str, heading: str) -> bool:
    return section_body(body, heading) is not None


def has_non_empty_section(body: str, heading: str) -> bool:
    section = section_body(body, heading)
    return section is not None and bool(section.strip())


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

    linked = section_body(body, "Linked issue")
    if linked is None or not LINKED_ISSUE_RE.search(linked):
        errors.append(
            "PR_BODY has no linked issue in its ## Linked issue section: "
            f"{LINK_HINT} (the reference must appear inside that section)"
        )
    for heading, hint in (("Summary", SUMMARY_HINT), ("Verification", VERIFICATION_HINT)):
        section = section_body(body, heading)
        if section is None:
            errors.append(f"PR_BODY is missing its ## {heading} section: {hint}")
        elif not section.strip():
            errors.append(
                f"PR_BODY ## {heading} section is empty outside HTML "
                f"comments and code fences: {hint} and fill it in"
            )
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
