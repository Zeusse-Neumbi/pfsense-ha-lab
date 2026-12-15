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

_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$")
_FENCE_OPEN_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")
_FENCE_CLOSE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t]*$")


def _strip_inline_comments(text: str) -> tuple[str, bool]:
    """Strip HTML comments from one line fragment.

    Returns the visible text and whether an unterminated comment is still
    open at the end of the fragment.
    """
    visible: list[str] = []
    rest = text
    while True:
        start = rest.find("<!--")
        if start == -1:
            visible.append(rest)
            return "".join(visible), False
        visible.append(rest[:start])
        end = rest.find("-->", start + 4)
        if end == -1:
            return "".join(visible), True
        rest = rest[end + 3:]


def _scan_lines(body: str, *, remove_comments: bool, mask_fences: bool) -> list[str]:
    """Single pass over the body tracking fenced code and HTML comments.

    Comment markers inside a fence are literal text and fence markers
    inside a comment do not open a fence. A fence closes only on a line
    using the opening character, repeated at least the opening length,
    with nothing but trailing whitespace after it.
    """
    out: list[str] = []
    fence_char: str | None = None
    fence_len = 0
    in_comment = False
    for line in body.splitlines():
        if fence_char is not None:
            out.append("" if mask_fences else line)
            close = _FENCE_CLOSE_RE.match(line)
            if (
                close
                and close.group(1)[0] == fence_char
                and len(close.group(1)) >= fence_len
            ):
                fence_char = None
            continue
        if in_comment:
            end = line.find("-->")
            if end == -1:
                out.append("" if remove_comments else line)
                continue
            in_comment = False
            remainder, in_comment = _strip_inline_comments(line[end + 3:])
            out.append(remainder if remove_comments else line)
            continue
        opening = _FENCE_OPEN_RE.match(line)
        if opening and not (
            opening.group(1)[0] == "`" and "`" in opening.group(2)
        ):
            fence_char = opening.group(1)[0]
            fence_len = len(opening.group(1))
            out.append("" if mask_fences else line)
            continue
        visible, in_comment = _strip_inline_comments(line)
        out.append(visible if remove_comments else line)
    return out


def strip_comments(body: str) -> str:
    """Remove HTML comments outside fenced code (unterminated to end)."""
    return "\n".join(_scan_lines(body or "", remove_comments=True, mask_fences=False))


def mask_code_fences(body: str) -> str:
    """Blank out fenced code blocks (``` or ~~~), preserving line count."""
    return "\n".join(_scan_lines(body or "", remove_comments=False, mask_fences=True))


def visible_body(body: str) -> str:
    """Body with HTML comments removed and code fences masked out."""
    return "\n".join(_scan_lines(body or "", remove_comments=True, mask_fences=True))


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
