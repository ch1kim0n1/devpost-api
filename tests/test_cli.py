from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import Request

from devpost_api.cli import main
from devpost_api.client import BatchFailure, ProjectBatchResult
from devpost_api.exceptions import DevpostAPIError
from devpost_api.models import GitHubRepo, ProjectDetails, SoftwareSummary


class _FakeClient:
    def __init__(self, **_: object) -> None:
        self.software = [
            SoftwareSummary(
                id=1, name="Alpha", slug="alpha", url="https://devpost.com/software/alpha"
            ),
            SoftwareSummary(
                id=2, name="Beta", slug="beta", url="https://devpost.com/software/beta"
            ),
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

    def collect_projects(
        self, slugs_or_urls: list[str], include_github: bool = False
    ) -> ProjectBatchResult:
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
        failures = (
            [BatchFailure(input_value="bad", error="not found")] if "bad" in slugs_or_urls else []
        )
        return ProjectBatchResult(projects=projects, failures=failures)

    def list_hackathon_project_urls(
        self, hackathon_slug_or_url: str, pages: int | None = 1
    ) -> list[str]:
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
        return GitHubRepo(
            owner="acme",
            name="repo",
            full_name="acme/repo",
            html_url="https://github.com/acme/repo",
        )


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


class _FixtureHeaders:
    def get_content_charset(self) -> str:
        return "utf-8"


class _FixtureResponse:
    def __init__(self, body: str) -> None:
        self.body = body.encode("utf-8")
        self.headers = _FixtureHeaders()

    def read(self) -> bytes:
        return self.body

    def __enter__(self) -> _FixtureResponse:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> bool:
        return False


class CLICommandTests(unittest.TestCase):
    """Exercise CLI dispatch and rendering through the real client with fixture HTTP bodies."""

    def _run_with_responses(
        self,
        argv: list[str],
        responses: dict[str, str],
    ) -> tuple[int, str, str, list[str]]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        requested_urls: list[str] = []

        def open_url(request: Request, timeout: float) -> _FixtureResponse:
            _ = timeout
            url = request.full_url
            requested_urls.append(url)
            for prefix, body in responses.items():
                if url.startswith(prefix):
                    return _FixtureResponse(body)
            raise AssertionError(f"Unexpected request URL: {url}")

        with patch("devpost_api.client.urlopen", side_effect=open_url):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = main(argv)
        return code, stdout.getvalue(), stderr.getvalue(), requested_urls

    def test_users_command_uses_real_client_and_renders_jsonl(self) -> None:
        code, output, err, requested_urls = self._run_with_responses(
            ["--format", "jsonl", "users", "--page", "2"],
            {
                "https://api.devpost.com/users?page=2": json.dumps(
                    {"users": [{"screen_name": "ada", "full_name": "Ada Lovelace"}]}
                )
            },
        )

        self.assertEqual(code, 0, err)
        self.assertEqual(
            json.loads(output), {"screen_name": "ada", "full_name": "Ada Lovelace", "photo": None}
        )
        self.assertEqual(requested_urls, ["https://api.devpost.com/users?page=2"])

    def test_hackathons_command_uses_status_filter_and_table_output(self) -> None:
        code, output, err, requested_urls = self._run_with_responses(
            ["--format", "table", "hackathons", "--status", "open"],
            {
                "https://devpost.com/api/hackathons": json.dumps(
                    {"hackathons": [{"id": 7, "title": "TreeHacks", "open_state": "open"}]}
                )
            },
        )

        self.assertEqual(code, 0, err)
        self.assertIn("TreeHacks", output)
        self.assertIn("open", output)
        self.assertEqual(len(requested_urls), 1)
        self.assertEqual(urlparse(requested_urls[0]).query, "page=1&status%5B%5D=open")

    def test_hackathon_projects_command_parses_fixture_gallery_and_renders_csv(self) -> None:
        gallery = '<a class="block-wrapper-link" href="/software/edge-one">One</a>'
        code, output, err, requested_urls = self._run_with_responses(
            ["--format", "csv", "hackathon-projects", "treehacks-2025"],
            {"https://treehacks-2025.devpost.com/project-gallery": gallery},
        )

        self.assertEqual(code, 0, err)
        self.assertEqual(output.splitlines(), ["value", "https://devpost.com/software/edge-one"])
        self.assertEqual(requested_urls, ["https://treehacks-2025.devpost.com/project-gallery"])

    def test_scout_command_fetches_gallery_and_project_through_real_client(self) -> None:
        gallery = '<a class="block-wrapper-link" href="/software/minimal-app">Minimal</a>'
        project = (
            Path(__file__).with_name("fixture_project_minimal.html").read_text(encoding="utf-8")
        )
        code, output, err, requested_urls = self._run_with_responses(
            ["scout", "treehacks-2025", "--pages", "1"],
            {
                "https://treehacks-2025.devpost.com/project-gallery": gallery,
                "https://devpost.com/software/minimal-app": project,
            },
        )

        self.assertEqual(code, 0, err)
        payload = json.loads(output)
        self.assertEqual(payload[0]["slug"], "minimal-app")
        self.assertEqual(payload[0]["name"], "Minimal App")
        self.assertEqual(
            set(requested_urls),
            {
                "https://treehacks-2025.devpost.com/project-gallery",
                "https://devpost.com/software/minimal-app",
            },
        )

    def test_network_errors_return_cli_error_status(self) -> None:
        stderr = io.StringIO()
        with patch("devpost_api.client.urlopen", side_effect=URLError("offline")):
            with redirect_stderr(stderr):
                code = main(["--retries", "1", "users"])

        self.assertEqual(code, 2)
        self.assertIn("Network error", stderr.getvalue())

    def test_invalid_page_count_is_rejected_by_cli(self) -> None:
        stderr = io.StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit) as raised:
            main(["hackathon-projects", "treehacks-2025", "--pages", "0"])

        self.assertEqual(raised.exception.code, 2)
        self.assertIn("pages must be >= 1", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
