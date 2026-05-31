"""Regression tests for audited defects (issues #8, #10, #11, #15, #16, #17, #18)."""

from __future__ import annotations

import importlib.metadata
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO
from unittest.mock import patch
from urllib.error import HTTPError

import devpost_api
from devpost_api.cli import main
from devpost_api.client import (
    DEVPOST_USERS_API,
    DevpostClient,
    GitHubRepoBatchResult,
    ProjectBatchResult,
    RetryConfig,
)
from devpost_api.exceptions import DevpostAPIError, ParseError, RateLimitError
from devpost_api.parsing import parse_project_details, to_hackathon_url, to_project_url


class _FakeHeaders:
    def __init__(self, charset: str | None = None) -> None:
        self._charset = charset

    def get_content_charset(self) -> str | None:
        return self._charset


class _FakeResponse:
    def __init__(self, body: bytes | str, charset: str | None = None) -> None:
        self._body = body.encode("utf-8") if isinstance(body, str) else body
        self.headers = _FakeHeaders(charset)

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


def _http_error(url: str, status: int, body: str = "", headers: dict[str, str] | None = None) -> HTTPError:
    return HTTPError(url, status, "error", hdrs=headers or {}, fp=BytesIO(body.encode("utf-8")))


# --- Issue #8: CLI serializes real model dataclasses across every format ---


_SOFTWARE_JSON = json.dumps(
    {
        "software": [
            {"id": 1, "name": "Alpha", "slug": "alpha", "url": "https://devpost.com/software/alpha"},
            {"id": 2, "name": "Beta", "slug": "beta", "url": "https://devpost.com/software/beta"},
        ]
    }
)


class CLISerializationTests(unittest.TestCase):
    """End-to-end CLI runs against a real DevpostClient (urlopen mocked).

    This exercises the production dataclass -> primitive serialization path that
    the prior fake-client tests skipped, which is what hid the _json_default /
    not-serializable break (issue #8).
    """

    def _run_software(self, argv: list[str]) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with patch("devpost_api.client.urlopen", return_value=_FakeResponse(_SOFTWARE_JSON)):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = main(argv)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_json_default_format_serializes_dataclasses(self) -> None:
        code, output, err = self._run_software(["software"])
        self.assertEqual(code, 0, err)
        payload = json.loads(output)
        self.assertEqual(payload[0]["name"], "Alpha")
        self.assertEqual(payload[1]["slug"], "beta")

    def test_jsonl_format_serializes_dataclasses(self) -> None:
        code, output, err = self._run_software(["--format", "jsonl", "software"])
        self.assertEqual(code, 0, err)
        lines = [line for line in output.splitlines() if line.strip()]
        self.assertEqual(len(lines), 2)
        self.assertEqual(json.loads(lines[0])["name"], "Alpha")

    def test_csv_format_with_fields_filters_real_model_fields(self) -> None:
        code, output, err = self._run_software(["--format", "csv", "--fields", "name,url", "software"])
        self.assertEqual(code, 0, err)
        self.assertIn("name,url", output)
        self.assertIn("Alpha,https://devpost.com/software/alpha", output)
        self.assertNotIn("slug", output.splitlines()[0])

    def test_table_format_renders_columns_from_models(self) -> None:
        code, output, err = self._run_software(["--format", "table", "software"])
        self.assertEqual(code, 0, err)
        self.assertIn("name", output)
        self.assertIn("Alpha", output)
        self.assertIn("Beta", output)


# --- Issue #11: SSRF allowlist on project/hackathon URL normalization ---


class SSRFTests(unittest.TestCase):
    def test_to_project_url_rejects_non_devpost_host(self) -> None:
        with self.assertRaises(ValueError):
            to_project_url("http://169.254.169.254/latest/meta-data/")

    def test_to_project_url_rejects_localhost(self) -> None:
        with self.assertRaises(ValueError):
            to_project_url("http://localhost:8080/admin")

    def test_to_project_url_rejects_non_http_scheme(self) -> None:
        with self.assertRaises(ValueError):
            to_project_url("file:///etc/passwd")

    def test_to_project_url_allows_devpost_subdomain(self) -> None:
        url = "https://treehacks.devpost.com/software/foo"
        self.assertEqual(to_project_url(url), url)

    def test_to_hackathon_url_rejects_arbitrary_host(self) -> None:
        with self.assertRaises(ValueError):
            to_hackathon_url("https://evil.com/project-gallery")

    def test_to_hackathon_url_rejects_bare_non_devpost_domain(self) -> None:
        with self.assertRaises(ValueError):
            to_hackathon_url("evil.com")

    def test_get_project_metadata_host_makes_no_request(self) -> None:
        client = DevpostClient()
        with patch("devpost_api.client.urlopen") as mocked:
            with self.assertRaises(DevpostAPIError):
                client.get_project("http://169.254.169.254/latest/meta-data/")
        mocked.assert_not_called()


# --- Issue #10: parse-miss vs genuine-empty ---


class ParseDriftTests(unittest.TestCase):
    def test_strict_parse_raises_when_no_name(self) -> None:
        with self.assertRaises(ParseError):
            parse_project_details(
                "https://devpost.com/software/x",
                "<html><body><p>nothing useful</p></body></html>",
                strict=True,
            )

    def test_non_strict_parse_returns_empty_name(self) -> None:
        details = parse_project_details(
            "https://devpost.com/software/x",
            "<html><body><p>nothing useful</p></body></html>",
        )
        self.assertEqual(details.name, "")

    def test_list_missing_key_raises_parse_error(self) -> None:
        client = DevpostClient()
        with patch("devpost_api.client.urlopen", return_value=_FakeResponse('{"unexpected": 1}')):
            with self.assertRaises(ParseError):
                client.list_users(page=1)

    def test_list_present_but_empty_returns_empty(self) -> None:
        client = DevpostClient()
        with patch("devpost_api.client.urlopen", return_value=_FakeResponse('{"users": []}')):
            self.assertEqual(client.list_users(page=1), [])


# --- Issue #15: GitHub 403 rate-limit + bounded Retry-After ---


class RateLimitTests(unittest.TestCase):
    def test_github_403_rate_limit_surfaces_as_rate_limit_error(self) -> None:
        client = DevpostClient(retry_config=RetryConfig(max_attempts=1))
        err = _http_error(
            "https://api.github.com/repos/a/b",
            403,
            "limited",
            headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "0"},
        )
        with patch("devpost_api.client.urlopen", side_effect=[err]):
            with self.assertRaises(RateLimitError):
                client.get_github_repo("a/b")

    def test_403_without_rate_limit_headers_is_plain_http_error(self) -> None:
        client = DevpostClient(retry_config=RetryConfig(max_attempts=1))
        err = _http_error("https://api.github.com/repos/a/b", 403, "forbidden")
        with patch("devpost_api.client.urlopen", side_effect=[err]):
            with self.assertRaises(DevpostAPIError) as ctx:
                client.get_github_repo("a/b")
        self.assertNotIsInstance(ctx.exception, RateLimitError)

    def test_retry_after_is_bounded_by_max_backoff(self) -> None:
        client = DevpostClient(
            retry_config=RetryConfig(max_attempts=2, max_backoff=8.0, jitter=0.0),
        )
        # Server demands a 1-day wait; we must cap it at max_backoff.
        err = _http_error(DEVPOST_USERS_API, 429, "limited", headers={"Retry-After": "86400"})
        side_effect = [err, _FakeResponse('{"users": []}')]
        slept: list[float] = []
        with patch("devpost_api.client.urlopen", side_effect=side_effect):
            with patch("devpost_api.client.time.sleep", side_effect=slept.append):
                client.list_users(page=1)
        self.assertEqual(slept, [8.0])

    def test_429_retries_then_succeeds(self) -> None:
        client = DevpostClient(retry_config=RetryConfig(max_attempts=2, backoff_factor=0.01, jitter=0.0))
        err = _http_error(DEVPOST_USERS_API, 429, "limited")
        with patch("devpost_api.client.urlopen", side_effect=[err, _FakeResponse('{"users": []}')]):
            with patch("devpost_api.client.time.sleep"):
                self.assertEqual(client.list_users(page=1), [])


# --- Issue #16: best-effort failure accounting ---


class BatchFailureAccountingTests(unittest.TestCase):
    def test_scout_report_records_failures(self) -> None:
        client = DevpostClient(max_workers=1)

        def fake_get_project(url: str, include_github: bool = False, *, raise_on_error: bool = True, strict: bool = False):
            _ = include_github, raise_on_error, strict
            if "bad" in url:
                raise DevpostAPIError("boom")
            return devpost_api.ProjectDetails(source_url=url, slug="ok", name="OK")

        with patch.object(
            client,
            "list_hackathon_project_urls",
            return_value=["https://devpost.com/software/ok", "https://devpost.com/software/bad"],
        ):
            with patch.object(client, "get_project", side_effect=fake_get_project):
                report = client.scout_hackathon_projects_report("treehacks-2025")
        self.assertIsInstance(report, ProjectBatchResult)
        self.assertEqual(len(report.projects), 1)
        self.assertEqual(len(report.failures), 1)
        self.assertIn("bad", report.failures[0].input_value)

    def test_collect_github_repos_records_failures(self) -> None:
        client = DevpostClient(max_workers=1)

        def fake_repo(value: str):
            if value == "bad":
                raise DevpostAPIError("nope")
            return devpost_api.GitHubRepo(
                owner="acme", name="repo", full_name="acme/repo", html_url="https://github.com/acme/repo"
            )

        with patch.object(client, "get_github_repo", side_effect=fake_repo):
            result = client.collect_github_repos(["acme/repo", "bad"])
        self.assertIsInstance(result, GitHubRepoBatchResult)
        self.assertEqual(len(result.repos), 1)
        self.assertEqual(len(result.failures), 1)

    def test_cli_scout_best_effort_reports_partial_failure(self) -> None:
        stdout = io.StringIO()
        client = DevpostClient(max_workers=1)

        def fake_report(hackathon, pages=1, include_github=False):  # type: ignore[no-untyped-def]
            _ = hackathon, pages, include_github
            return ProjectBatchResult(
                projects=[devpost_api.ProjectDetails(source_url="u", slug="ok", name="OK")],
                failures=[devpost_api.BatchFailure(input_value="bad", error="boom")],
            )

        with patch("devpost_api.cli.DevpostClient", return_value=client):
            with patch.object(client, "scout_hackathon_projects_report", side_effect=fake_report):
                with redirect_stdout(stdout):
                    code = main(["scout", "treehacks-2025", "--best-effort"])
        self.assertEqual(code, 3)
        payload = json.loads(stdout.getvalue())
        self.assertEqual(payload["total_failures"], 1)


# --- Issue #17: non-UTF-8 response is not an uncaught crash ---


class DecodeTests(unittest.TestCase):
    def test_non_utf8_body_does_not_raise_unicode_error(self) -> None:
        client = DevpostClient()
        # Latin-1 bytes that are invalid UTF-8, declared as latin-1.
        body = "café résumé".encode("latin-1")
        response = _FakeResponse(body, charset="latin-1")
        with patch("devpost_api.client.urlopen", return_value=response):
            text = client._get_text("https://devpost.com/software/x")
        self.assertIn("caf", text)

    def test_invalid_bytes_with_no_charset_fall_back_to_replace(self) -> None:
        client = DevpostClient()
        response = _FakeResponse(b"\xff\xfe\xfa", charset=None)
        with patch("devpost_api.client.urlopen", return_value=response):
            # Must not raise a raw UnicodeDecodeError.
            text = client._get_text("https://devpost.com/software/x")
        self.assertIsInstance(text, str)

    def test_unknown_charset_label_does_not_crash(self) -> None:
        client = DevpostClient()
        response = _FakeResponse('{"users": []}', charset="totally-made-up")
        with patch("devpost_api.client.urlopen", return_value=response):
            self.assertEqual(client.list_users(page=1), [])


# --- Issue #18: single-sourced version ---


class VersionTests(unittest.TestCase):
    def test_runtime_and_dist_version_agree(self) -> None:
        dist_version = importlib.metadata.version("devpost-api")
        self.assertEqual(dist_version, devpost_api.__version__)


if __name__ == "__main__":
    unittest.main()
