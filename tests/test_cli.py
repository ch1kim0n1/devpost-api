from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from devpost_api.cli import _build_parser, main
from devpost_api.client import BatchFailure, ProjectBatchResult
from devpost_api.exceptions import DevpostAPIError
from devpost_api.models import GitHubRepo, ProjectDetails, SoftwareSummary


class _FakeClient:
    def __init__(self, **_: object) -> None:
        self.software = [
            SoftwareSummary(id=1, name="Alpha", slug="alpha", url="https://devpost.com/software/alpha"),
            SoftwareSummary(id=2, name="Beta", slug="beta", url="https://devpost.com/software/beta"),
        ]

    def list_software(self, page: int = 1, query: str | None = None) -> list[SoftwareSummary]:
        _ = page, query
        return self.software

    def list_users(self, page: int = 1) -> list[object]:
        _ = page
        return []

    def list_hackathons(self, page: int = 1, status: str | None = None) -> list[object]:
        _ = page, status
        return []

    def get_project(
        self,
        slug_or_url: str,
        include_github: bool = False,
        *,
        raise_on_error: bool = True,
    ) -> ProjectDetails:
        _ = include_github, raise_on_error
        if slug_or_url == "bad":
            raise DevpostAPIError("not found")
        return ProjectDetails(
            source_url="https://devpost.com/software/example",
            slug="example",
            name="Example",
        )

    def collect_projects(self, slugs_or_urls: list[str], include_github: bool = False) -> ProjectBatchResult:
        _ = include_github
        projects = [
            ProjectDetails(
                source_url=f"https://devpost.com/software/{slug}",
                slug=slug,
                name=slug.title(),
            )
            for slug in slugs_or_urls
            if slug != "bad"
        ]
        failures = [BatchFailure(input_value="bad", error="not found")] if "bad" in slugs_or_urls else []
        return ProjectBatchResult(projects=projects, failures=failures)

    def list_hackathon_project_urls(self, hackathon_slug_or_url: str, pages: int | None = 1) -> list[str]:
        _ = hackathon_slug_or_url, pages
        return ["https://devpost.com/software/a"]

    def scout_hackathon_projects(
        self,
        hackathon_slug_or_url: str,
        pages: int | None = 1,
        include_github: bool = False,
        *,
        raise_on_error: bool = True,
    ) -> list[ProjectDetails]:
        _ = hackathon_slug_or_url, pages, include_github, raise_on_error
        return [ProjectDetails(source_url="https://devpost.com/software/a", slug="a", name="A")]

    def get_github_repo(self, url_or_owner_repo: str) -> GitHubRepo:
        if url_or_owner_repo == "bad":
            raise DevpostAPIError("bad github id")
        return GitHubRepo(owner="acme", name="repo", full_name="acme/repo", html_url="https://github.com/acme/repo")


class CLITests(unittest.TestCase):
    def _run(self, argv: list[str], stdin_text: str = "") -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        stdin = io.StringIO(stdin_text)
        with patch("devpost_api.cli.DevpostClient", _FakeClient):
            with patch("sys.stdin", stdin):
                with redirect_stdout(stdout), redirect_stderr(stderr):
                    code = main(argv)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_jsonl_format_outputs_one_json_object_per_line(self) -> None:
        code, output, _ = self._run(["--format", "jsonl", "software"])
        self.assertEqual(code, 0)
        lines = [line for line in output.splitlines() if line.strip()]
        self.assertEqual(len(lines), 2)
        first = json.loads(lines[0])
        self.assertEqual(first["name"], "Alpha")

    def test_csv_format_and_fields(self) -> None:
        code, output, _ = self._run(["--format", "csv", "--fields", "name,url", "software"])
        self.assertEqual(code, 0)
        self.assertIn("name,url", output)
        self.assertIn("Alpha,https://devpost.com/software/alpha", output)

    def test_project_batch_stdin_best_effort_returns_partial_failure_code(self) -> None:
        code, output, _ = self._run(
            ["project", "--stdin", "--best-effort"],
            stdin_text="one\nbad\ntwo\n",
        )
        self.assertEqual(code, 3)
        payload = json.loads(output)
        self.assertEqual(payload["total_inputs"], 3)
        self.assertEqual(len(payload["errors"]), 1)

    def test_github_batch_input_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            input_path = Path(tmpdir) / "repos.txt"
            input_path.write_text("acme/repo\nbad\n", encoding="utf-8")
            code, output, _ = self._run(
                ["--format", "json", "github", "--input-file", str(input_path), "--best-effort"],
            )
        self.assertEqual(code, 3)
        payload = json.loads(output)
        self.assertEqual(payload["total_inputs"], 2)
        self.assertEqual(len(payload["items"]), 1)
        self.assertEqual(len(payload["errors"]), 1)

    def test_github_token_environment_variable_is_default(self) -> None:
        with patch.dict(os.environ, {"DEVPOST_GITHUB_TOKEN": "test-token-value"}):
            args = _build_parser().parse_args(["github", "acme/repo"])
        self.assertEqual(args.github_token, "test-token-value")


if __name__ == "__main__":
    unittest.main()
