#!/usr/bin/env python3
"""Validate pull-request metadata (title + body) for CI (stdlib only).

Reads PR_TITLE and PR_BODY from the environment. Rules:

  - title matches the conventional-commit pattern with a type from
    feat|fix|docs|chore|test|refactor|ci|build|experiment|perf|style|revert
  - body contains a linked-issue reference (Closes|Fixes|Resolves|Refs #N,
    case-insensitive) *inside* the `## Linked issue` section
  - body contains `## Summary` and `## Verification` sections (headings
    case-insensitive) with non-empty visible text outside HTML comments
    and fenced code blocks

Parsing (a practical CommonMark subset): headings/fences may be indented
by up to three spaces (four or more is neither); headings, fences, or
issue references inside HTML comments or fenced blocks do not count, and
markers inside the other construct or an inline code span change no
state. Inline code counts as visible text for Summary/Verification
(`` `make check` ``), but a linked-issue reference inside inline code
does not count (a quoted example). Backslash-escaped punctuation is
literal: `` \\` `` opens no code span, `` \\< `` no comment, `` \\## ``
is no heading. Exit 1 with actionable errors, 0 when valid.
"""
import os
import re
import string
import sys

CONVENTIONAL_TYPES = (
    "feat", "fix", "docs", "chore", "test", "refactor", "ci", "build",
    "experiment", "perf", "style", "revert",
)
TITLE_RE = re.compile(
    r"^(" + "|".join(CONVENTIONAL_TYPES) + r")(\([a-z0-9/_-]+\))?: .+"
)
LINKED_ISSUE_RE = re.compile(
    r"(?<![\w\\])(?:Closes|Fixes|Resolves|Refs)\s+#\d+\b", re.IGNORECASE
)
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
_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)[ \t]*$")
# A fence may be indented by at most three spaces (see module docstring).
_FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_FENCE_CLOSE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*$")
_PUNCTUATION = frozenset(string.punctuation)


def _run_end(text: str, start: int) -> int:
    end = start
    while end < len(text) and text[end] == text[start]:
        end += 1
    return end


def _code_span_end(text: str, start: int, run_len: int) -> int | None:
    """End of the code span opened at ``start``, or None if unclosed here."""
    index = start + run_len
    while True:
        opening = text.find("`", index)
        if opening == -1:
            return None
        end = _run_end(text, opening)
        if end - opening == run_len:
            return end
        index = end


def _inline(text: str, *, blank_code: bool) -> tuple[str, bool]:
    """Scan one line's inline markup; return (text, comment-still-open).

    ``blank_code=False`` strips HTML comments (code spans/escapes kept
    verbatim, so ``<!--`` in backticks or escaped opens no comment);
    ``blank_code=True`` (comments already stripped) blanks code spans to
    spaces and unescapes punctuation to the literal character.
    """
    out: list[str] = []
    index = 0
    while index < len(text):
        if not blank_code and text.startswith("<!--", index):
            end = text.find("-->", index + 4)
            if end == -1:
                return "".join(out), True
            index = end + 3
            continue
        char = text[index]
        nxt = text[index + 1] if index + 1 < len(text) else ""
        if char == "\\" and nxt in _PUNCTUATION:
            out.append(nxt if blank_code else text[index : index + 2])
            index += 2
            continue
        if char == "`":
            end = _run_end(text, index)
            span_end = _code_span_end(text, index, end - index)
            if span_end is None:
                out.append(text[index:end])
                index = end
            elif blank_code:
                out.append(" " * (span_end - index))
                index = span_end
            else:
                out.append(text[index:span_end])
                index = span_end
            continue
        if blank_code:
            out.append(char)
            index += 1
            continue
        # Plain text up to the next special token; stopping at backslashes
        # lets the escape branch above consume an escaped marker first.
        next_special = len(text)
        for token in ("<!--", "`", "\\"):
            found = text.find(token, index + 1)
            if found != -1:
                next_special = min(next_special, found)
        out.append(text[index:next_special])
        index = next_special
    return "".join(out), False


def _visible_lines(body: str) -> list[str]:
    """Lines with HTML comments removed and fenced blocks masked out.

    Comment markers inside a fence are literal and fence markers inside a
    comment open nothing. A fence closes only on a line with the opening
    character repeated at least the opening length and nothing but
    trailing whitespace after it.
    """
    out: list[str] = []
    fence_char: str | None = None
    fence_len = 0
    in_comment = False
    for line in body.splitlines():
        if fence_char is not None:
            out.append("")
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
                out.append("")
                continue
            remainder, in_comment = _inline(line[end + 3 :], blank_code=False)
            out.append(remainder)
            continue
        opening = _FENCE_OPEN_RE.match(line)
        if opening and not (opening.group(1)[0] == "`" and "`" in opening.group(2)):
            fence_char, fence_len = opening.group(1)[0], len(opening.group(1))
            out.append("")
            continue
        visible, in_comment = _inline(line, blank_code=False)
        out.append(visible)
    return out


def visible_body(body: str) -> str:
    """Body with HTML comments removed and code fences masked out."""
    return "\n".join(_visible_lines(body or ""))


def _heading(line: str) -> tuple[int, str] | None:
    """(level, lowercase name) for an ATX heading line, else None."""
    match = _HEADING_RE.match(line)
    if not match:
        return None
    name = re.sub(r"[ \t]+#+$", "", match.group(2)).strip()
    return len(match.group(1)), name.lower()


def _section_bodies(visible: str, heading: str) -> list[str]:
    """Bodies of every `## heading` section in already-visible text."""
    wanted = heading.strip().lower()
    bodies: list[str] = []
    collected: list[str] | None = None
    for line in visible.splitlines():
        parsed = _heading(line)
        if parsed is not None and parsed[0] <= 2:
            if collected is not None:
                bodies.append("\n".join(collected))
            collected = [] if parsed == (2, wanted) else None
            continue
        if collected is not None:
            collected.append(line)
    if collected is not None:
        bodies.append("\n".join(collected))
    return bodies


def section_body(body: str, heading: str) -> str | None:
    """Text under the first `## heading` (visible markdown), or None."""
    bodies = _section_bodies(visible_body(body), heading)
    return bodies[0] if bodies else None


def has_section(body: str, heading: str) -> bool:
    return section_body(body, heading) is not None


def has_non_empty_section(body: str, heading: str) -> bool:
    return any(s.strip() for s in _section_bodies(visible_body(body), heading))


def validate(title: str | None, body: str | None) -> list[str]:
    """Return actionable errors for a PR title/body pair ([] = valid)."""
    if title is not None and not isinstance(title, str):
        raise TypeError(f"title must be str or None, not {type(title).__name__}")
    if body is not None and not isinstance(body, str):
        raise TypeError(f"body must be str or None, not {type(body).__name__}")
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
    visible = visible_body(body)
    linked_text = "\n".join(
        _inline(line, blank_code=True)[0]
        for section in _section_bodies(visible, "Linked issue")
        for line in section.splitlines()
    )
    if not LINKED_ISSUE_RE.search(linked_text):
        errors.append(
            "PR_BODY has no linked issue in its ## Linked issue section: "
            f"{LINK_HINT} (the reference must appear inside that section, "
            "outside comments, code fences, and inline code)"
        )
    hints = (("Summary", SUMMARY_HINT), ("Verification", VERIFICATION_HINT))
    for heading, hint in hints:
        sections = _section_bodies(visible, heading)
        if not sections:
            errors.append(f"PR_BODY is missing its ## {heading} section: {hint}")
        elif not any(s.strip() for s in sections):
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
