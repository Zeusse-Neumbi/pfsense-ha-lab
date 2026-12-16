#!/usr/bin/env python3
"""Enforce that every linked issue carries the `status:ready` label.

Reads PR_BODY, GITHUB_REPOSITORY, and a token (GITHUB_TOKEN, falling back
to GH_TOKEN) from the environment; GITHUB_API_URL overrides the default
https://api.github.com base URL. Linked issues are parsed with the same
grammar as tools/check_pr_metadata.py (Closes|Fixes|Resolves|Refs #N),
deduplicated preserving order. Fails closed when the body is empty, no
issue is linked, any issue cannot be fetched, or any linked issue lacks
the exact `status:ready` label. Network access happens only in CI via
the injected fetcher's default; unit tests inject an offline fetcher.
Exit 1 with actionable errors, 0 when every linked issue is ready.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence

REQUIRED_LABEL = "status:ready"
DEFAULT_API_URL = "https://api.github.com"
# Same reference grammar as check_pr_metadata.LINKED_ISSUE_RE, capturing N.
LINKED_ISSUE_RE = re.compile(r"\b(?:Closes|Fixes|Resolves|Refs) #(\d+)\b")
LINK_HINT = "add a line such as 'Closes #12' (or 'Refs #12') in ## Linked issue"
READY_HINT = (
    "satisfy the issue's completeness checklist, then add the "
    f"'{REQUIRED_LABEL}' label"
)

FetchLabels = Callable[[int], Sequence[str]]


def extract_linked_issues(body: str | None) -> list[int]:
    """Return linked issue numbers from a PR body, deduplicated in order."""
    numbers: list[int] = []
    for match in LINKED_ISSUE_RE.finditer(body or ""):
        number = int(match.group(1))
        if number not in numbers:
            numbers.append(number)
    return numbers


def parse_labels(payload: object) -> list[str]:
    """Extract label names from a GitHub issue payload; raise on malformed."""
    if not isinstance(payload, dict):
        raise TypeError("issue response is not a JSON object")
    raw = payload.get("labels")
    if not isinstance(raw, list):
        raise TypeError("issue response has no 'labels' list")
    names: list[str] = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            raise TypeError("issue response has a malformed label entry")
        names.append(item["name"])
    return names


def fetch_issue_labels(
    repo: str, number: int, token: str, api_url: str = DEFAULT_API_URL
) -> list[str]:
    """Fetch label names for one issue via the GitHub API; raise on failure."""
    url = f"{api_url.rstrip('/')}/repos/{repo}/issues/{number}"
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "check-issue-ready",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, UnicodeDecodeError, ValueError) as error:
        raise RuntimeError(f"GET {url} failed: {error}") from error
    try:
        return parse_labels(payload)
    except TypeError as error:
        raise RuntimeError(f"GET {url} returned malformed labels: {error}") from error


def validate(body: str | None, fetch_labels: FetchLabels) -> list[str]:
    """Return actionable errors ([] = every linked issue is status:ready)."""
    if not (body and body.strip()):
        return [f"PR_BODY is empty or unset: {LINK_HINT}"]
    numbers = extract_linked_issues(body)
    if not numbers:
        return [f"PR_BODY has no linked issue: {LINK_HINT}"]
    errors: list[str] = []
    for number in numbers:
        try:
            labels = fetch_labels(number)
        # Fail closed on expected fetch failures: HTTP/network errors are
        # wrapped as RuntimeError by fetch_issue_labels; OSError covers raw
        # URLError, TypeError/ValueError cover malformed payloads.
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            errors.append(f"issue #{number}: could not fetch labels ({error})")
            continue
        if (
            isinstance(labels, (str, bytes))
            or not isinstance(labels, (list, tuple))
            or any(not isinstance(label, str) for label in labels)
        ):
            errors.append(f"issue #{number}: malformed labels response")
        elif REQUIRED_LABEL not in labels:
            errors.append(f"issue #{number}: missing '{REQUIRED_LABEL}': {READY_HINT}")
    return errors


def main(argv: list[str] | None = None, fetch_labels: FetchLabels | None = None) -> int:
    errors: list[str] = []
    fetcher = fetch_labels
    if fetcher is None:
        repo = (os.environ.get("GITHUB_REPOSITORY") or "").strip()
        token = (
            os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
        ).strip()
        if not repo:
            errors.append("GITHUB_REPOSITORY is empty or unset: set it to 'owner/repo'")
        if not token:
            errors.append(
                "GITHUB_TOKEN is empty or unset (GH_TOKEN accepted): "
                "set the token used to fetch linked-issue labels"
            )
        if not errors:
            api_url = (os.environ.get("GITHUB_API_URL") or DEFAULT_API_URL).strip()

            def default_fetcher(
                number: int,
                repo: str = repo,
                token: str = token,
                api_url: str = api_url,
            ) -> list[str]:
                return fetch_issue_labels(repo, number, token, api_url)

            fetcher = default_fetcher

    numbers = extract_linked_issues(os.environ.get("PR_BODY"))
    if fetcher is not None:
        errors.extend(validate(os.environ.get("PR_BODY"), fetcher))
    if errors:
        print("check-issue-ready: FAILED")
        for error in errors:
            print(f"  - {error}")
        return 1
    linked = ", ".join(f"#{number}" for number in numbers)
    print(f"check-issue-ready: OK ({linked} {REQUIRED_LABEL})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
