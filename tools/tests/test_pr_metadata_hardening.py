"""Focused tests for tools/check_pr_metadata.py hardening (issue #45)."""
import importlib.util
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parents[1]


def _load_tool(name: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


meta = _load_tool("check_pr_metadata")


def make_body(link="Closes #3", summary="Do the thing.", verification="ran make check",
              linked_h="## Linked issue", summary_h="## Summary",
              verification_h="## Verification"):
    return (
        f"{linked_h}\n\n{link}\n\n{summary_h}\n\n{summary}\n\n"
        f"{verification_h}\n\n{verification}\n"
    )


class Hardening(unittest.TestCase):
    def assertFails(self, body, needle, title="fix: x"):
        errors = meta.validate(title, body)
        self.assertTrue(any(needle in e.lower() for e in errors), errors)

    def assertPasses(self, body, title="fix: x"):
        self.assertEqual(meta.validate(title, body), [])

    def test_titles_all_types_including_new(self):
        for typ in meta.CONVENTIONAL_TYPES:
            for title in (f"{typ}: do work", f"{typ}(ci): do work"):
                self.assertPasses(make_body(), title)
        for title in ("feature: do work", "updated stuff", "fix do work", "fix:"):
            self.assertFails(make_body(), "conventional", title)
        for args in ((3, make_body()), ("fix: x", b"body")):
            with self.assertRaises(TypeError):
                meta.validate(*args)  # type: ignore[arg-type]

    def test_linked_keyword_and_heading_case_insensitive(self):
        for kw in ("closes", "Fixes", "RESOLVES", "Refs", "cLoSeS"):
            self.assertPasses(make_body(link=f"{kw} #12", linked_h="## linked ISSUE"))

    def test_linked_reference_must_be_in_linked_section(self):
        for body in (
            "Closes #3\n\n" + make_body(link="see the tracker"),
            make_body(link="see the tracker", summary="Closes #3 in prose"),
            make_body(link="see the tracker", verification="ran it; Closes #3"),
        ):
            self.assertFails(body, "linked issue")

    def test_linked_reference_spoofs_fail(self):
        for link in (
            "<!-- Closes #3 -->",
            "<!-- Use `Closes #N` to close it. -->\nCloses #",
            "```text\nCloses #3\n```",
            "`Closes #3`",  # inline code: quoted example, not a reference
            r"\Closes #3",
            "Closes #",
            "Closes #x",
        ):
            self.assertFails(make_body(link=link), "linked issue")
        self.assertPasses(make_body(link="Example: `Closes #99`.\nCloses #3"))

    def test_heading_case_indent_and_closing_hashes(self):
        variants = [
            {"summary_h": "## summary", "verification_h": "## VERIFICATION"},
            {"summary_h": " ## Summary", "linked_h": "   ## Linked issue"},
            {"summary_h": "## Summary ##", "verification_h": "## Verification #"},
            {"summary": "Do it.\n\n### Details\n\nMore."},  # subheading stays in section
        ]
        for overrides in variants:
            self.assertPasses(make_body(**overrides))
        for heading in ("    ## Summary", r"\## Summary"):
            self.assertFails(make_body(summary_h=heading), "summary")

    def test_empty_sections_outside_comments_and_fences(self):
        for content in (
            "   \n\t\n", "<!-- TODO -->", "<!-- multi\nline\n-->",
            "<!-- unterminated", "```text\nmake check\n```",
            "~~~\nmake check\n~~~", "<!-- TODO -->\n```\nmake check\n```",
        ):
            for field in ("summary", "verification"):
                self.assertFails(make_body(**{field: content}), "empty")

    def test_inline_code_counts_as_visible_but_fenced_command_does_not(self):
        self.assertPasses(make_body(verification="`make check`"))
        self.assertPasses(make_body(summary="Run `make check`."))
        self.assertFails(make_body(verification="```bash\nmake check\n```"), "empty")

    def test_headings_in_fence_or_comment_do_not_count(self):
        bodies = [
            "## Linked issue\n\nCloses #3\n\n```markdown\n## Summary\n\n"
            "x\n\n## Verification\n\nx\n```\n",
            "## Linked issue\n\nCloses #3\n\n<!--\n## Summary\n\n"
            "## Verification\n-->\n",
        ]
        for body in bodies:
            self.assertFails(body, "summary")
            self.assertFails(body, "verification")

    def test_comment_and_fence_markers_in_other_constructs_are_inert(self):
        for summary in (
            "text\n\n```html\n<!--\n```",  # comment marker inside fence
            "text\n\n<!--\n```\nstill comment\n-->",  # fence inside comment
            r"Escaped \` then `<!--` and ``x --> y`` spans.",  # inline code
        ):
            self.assertPasses(make_body(summary=summary))

    def test_unterminated_comment_hides_following_section(self):
        self.assertFails(make_body(summary="text <!-- TODO"), "verification")

    def test_fence_indent_and_length_rules(self):
        # Indented (2 spaces, e.g. in a list) fence masks and closes.
        listed = (
            "## Linked issue\n\nCloses #3\n\n## Summary\n\n- item\n\n"
            "  ```text\n  ## Verification\n\n  fake\n  ```\n\n"
            "## Verification\n\nran make check\n"
        )
        self.assertPasses(listed)
        # Four-space pseudo-opener is not a fence: real headings count.
        self.assertPasses(make_body(summary="text\n\n    ```\n\nstill text"))
        # Four-space pseudo-closer and shorter/trailing-text closers do
        # not close a fence, so the headings inside stay hidden.
        hidden = (
            "## Linked issue\n\nCloses #3\n\n````markdown\n```\n## Summary\n\n"
            "    ```\n## Verification\n\nexample\n```` trailing\n```\n"
        )
        self.assertFails(hidden, "summary")
        # A longer closing fence does close.
        longer = (
            "## Linked issue\n\nCloses #3\n\n```markdown\n## Summary\n"
            "````\n\n## Summary\n\nreal\n\n## Verification\n\nran it\n"
        )
        self.assertPasses(longer)


if __name__ == "__main__":
    unittest.main()
