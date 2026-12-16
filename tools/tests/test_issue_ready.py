"""Unit tests for tools/check_issue_ready.py (stdlib unittest, offline)."""
import contextlib
import importlib.util
import io
import json
import os
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

TOOLS_DIR = Path(__file__).resolve().parents[1]


def _load_tool(name: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


check_issue_ready = _load_tool("check_issue_ready")


def fetch_from(mapping):
    """Offline fetcher: Exception values are raised, others returned as-is."""

    def _fetch(number):
        value = mapping[number]
        if isinstance(value, Exception):
            raise value
        return value

    return _fetch


def _run_main(fetch_labels=None, env=None):
    out = io.StringIO()
    with mock.patch.dict(os.environ, env or {}, clear=True):
        with contextlib.redirect_stdout(out):
            code = check_issue_ready.main(fetch_labels=fetch_labels)
    return code, out.getvalue()



class TestExtractLinkedIssues(unittest.TestCase):
    def test_multiple_refs_preserve_order(self):
        body = "Closes #3\nRefs #1\nFixes #20\n"
        self.assertEqual(check_issue_ready.extract_linked_issues(body), [3, 1, 20])

    def test_duplicates_deduplicated(self):
        body = "Closes #7 and Refs #7, Resolves #7"
        self.assertEqual(check_issue_ready.extract_linked_issues(body), [7])

    def test_plain_or_lowercase_refs_do_not_count(self):
        self.assertEqual(check_issue_ready.extract_linked_issues("see #7"), [])
        self.assertEqual(check_issue_ready.extract_linked_issues("closes #7"), [])


class TestValidate(unittest.TestCase):
    def test_empty_body_fails(self):
        for body in (None, "", "  \n"):
            errors = check_issue_ready.validate(body, fetch_from({}))
            self.assertTrue(any("PR_BODY is empty" in e for e in errors), errors)

    def test_no_linked_issue_fails(self):
        errors = check_issue_ready.validate("## Summary\n\ndone\n", fetch_from({}))
        self.assertTrue(any("no linked issue" in e for e in errors), errors)

    def test_ready_issue_passes(self):
        fetch = fetch_from({42: ["type:chore", "status:ready"]})
        self.assertEqual(check_issue_ready.validate("Closes #42", fetch), [])

    def test_missing_ready_label_fails(self):
        fetch = fetch_from({42: ["type:chore"]})
        errors = check_issue_ready.validate("Closes #42", fetch)
        self.assertTrue(any("#42" in e and "status:ready" in e for e in errors), errors)

    def test_one_unready_of_many_fails(self):
        fetch = fetch_from({1: ["status:ready"], 2: []})
        errors = check_issue_ready.validate("Closes #1 Refs #2", fetch)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("#2", errors[0])

    def test_fetch_exception_fails_closed(self):
        fetch = fetch_from({42: RuntimeError("GET .../issues/42 failed: HTTP 404")})
        errors = check_issue_ready.validate("Closes #42", fetch)
        self.assertTrue(any("could not fetch" in e for e in errors), errors)

    def test_malformed_labels_fail_closed(self):
        for labels in (None, "status:ready", ["status:ready", 42]):
            errors = check_issue_ready.validate(
                "Closes #42", fetch_from({42: labels})
            )
            self.assertTrue(any("malformed" in e for e in errors), (labels, errors))


class TestParseLabels(unittest.TestCase):
    def test_valid_payload(self):
        payload = {"labels": [{"name": "status:ready"}, {"name": "type:bug"}]}
        self.assertEqual(
            check_issue_ready.parse_labels(payload), ["status:ready", "type:bug"]
        )

    def test_malformed_payloads_raise(self):
        bad = [
            None,
            [],
            {},
            {"labels": "status:ready"},
            {"labels": [{"name": 42}]},
            {"labels": ["status:ready"]},
        ]
        for payload in bad:
            with self.assertRaises(ValueError, msg=payload):
                check_issue_ready.parse_labels(payload)


class _FakeResponse:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self._body


class TestFetchIssueLabels(unittest.TestCase):
    def test_request_url_headers_and_labels(self):
        payload = {"labels": [{"name": "status:ready"}]}
        with mock.patch(
            "urllib.request.urlopen", return_value=_FakeResponse(payload)
        ) as urlopen:
            labels = check_issue_ready.fetch_issue_labels(
                "o/r", 42, "tok", "https://api.example.test/"
            )
        self.assertEqual(labels, ["status:ready"])
        request = urlopen.call_args[0][0]
        self.assertEqual(request.full_url, "https://api.example.test/repos/o/r/issues/42")
        self.assertEqual(request.get_header("Authorization"), "Bearer tok")
        self.assertEqual(request.get_header("Accept"), "application/vnd.github+json")
        self.assertEqual(request.get_header("X-github-api-version"), "2022-11-28")

    def test_http_error_raises(self):
        error = urllib.error.HTTPError(
            "https://api.example.test/repos/o/r/issues/42", 404, "Not Found", {}, None
        )
        with mock.patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(RuntimeError):
                check_issue_ready.fetch_issue_labels("o/r", 42, "tok")


class TestMain(unittest.TestCase):
    def test_success_with_injected_fetcher(self):
        env = {"PR_BODY": "Closes #42", "GITHUB_REPOSITORY": "o/r",
               "GITHUB_TOKEN": "test-token"}
        code, output = _run_main(fetch_from({42: ["status:ready"]}), env)
        self.assertEqual(code, 0, output)
        self.assertIn("check-issue-ready: OK (#42 status:ready)", output)

    def test_missing_token_and_repo_fail(self):
        code, output = _run_main(env={"PR_BODY": "Closes #42"})
        self.assertEqual(code, 1, output)
        self.assertIn("GITHUB_REPOSITORY", output)
        self.assertIn("GITHUB_TOKEN", output)

    def test_missing_token_only_fails(self):
        env = {"PR_BODY": "Closes #42", "GITHUB_REPOSITORY": "o/r"}
        code, output = _run_main(env=env)
        self.assertEqual(code, 1, output)
        self.assertIn("GITHUB_TOKEN", output)

    def test_gh_token_fallback_reaches_fetcher(self):
        env = {"PR_BODY": "Closes #42", "GITHUB_REPOSITORY": "o/r",
               "GH_TOKEN": "test-token"}
        out = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(
                    check_issue_ready, "fetch_issue_labels",
                    return_value=["status:ready"],
                ) as fetch:
            with contextlib.redirect_stdout(out):
                code = check_issue_ready.main()
        self.assertEqual(code, 0, out.getvalue())
        fetch.assert_called_once_with("o/r", 42, "test-token",
                                       "https://api.github.com")


if __name__ == "__main__":
    unittest.main()
