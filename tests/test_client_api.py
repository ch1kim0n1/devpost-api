from __future__ import annotations

import threading
import unittest
from unittest.mock import patch

from devpost_api.client import (
    DEVPOST_HACKATHONS_API,
    DEVPOST_SOFTWARE_API,
    DEVPOST_USERS_API,
    DevpostClient,
)
from devpost_api.exceptions import DevpostAPIError, GitHubResolutionError, ParseError
from devpost_api.models import GitHubRepo, HackathonProjectsPage, ProjectDetails


class ClientAPITests(unittest.TestCase):
    def test_list_software_parses_items_and_query(self) -> None:
        client = DevpostClient()
        payload = {
            "software": [
                {
                    "id": 7,
                    "name": "Demo",
                    "slug": "demo",
                    "url": "https://devpost.com/software/demo",
                }
            ]
        }
        with patch.object(client, "_get_json", return_value=payload) as get_json:
            items = client.list_software(page=2, query="demo")
        self.assertEqual(items[0].name, "Demo")
        get_json.assert_called_once_with(DEVPOST_SOFTWARE_API, params={"page": 2, "query": "demo"})

    def test_list_software_rejects_unexpected_payload(self) -> None:
        with patch.object(DevpostClient, "_get_json", return_value={}):
            with self.assertRaises(ParseError):
                DevpostClient().list_software()

    def test_list_users_parses_items(self) -> None:
        client = DevpostClient()
        with patch.object(
            client,
            "_get_json",
            return_value={"users": [{"screen_name": "ada", "full_name": "Ada Lovelace"}]},
        ) as get_json:
            items = client.list_users(page=3)
        self.assertEqual(items[0].full_name, "Ada Lovelace")
        get_json.assert_called_once_with(DEVPOST_USERS_API, params={"page": 3})

    def test_list_users_rejects_unexpected_payload(self) -> None:
        with patch.object(DevpostClient, "_get_json", return_value={"users": None}):
            with self.assertRaises(ParseError):
                DevpostClient().list_users()

    def test_list_hackathons_parses_items_and_status(self) -> None:
        client = DevpostClient()
        payload = {
            "hackathons": [
                {"id": 9, "title": "Build Day", "displayed_location": {"location": "Online"}}
            ]
        }
        with patch.object(client, "_get_json", return_value=payload) as get_json:
            items = client.list_hackathons(page=2, status="upcoming")
        self.assertEqual(items[0].location, "Online")
        get_json.assert_called_once_with(
            DEVPOST_HACKATHONS_API, params={"page": 2, "status[]": "upcoming"}
        )

    def test_list_hackathons_rejects_unexpected_payload(self) -> None:
        with patch.object(DevpostClient, "_get_json", return_value={"hackathons": "bad"}):
            with self.assertRaises(ParseError):
                DevpostClient().list_hackathons()

    def test_get_hackathon_projects_page_parses_gallery(self) -> None:
        client = DevpostClient()
        html = '<a href="/software/first">First</a><a href="/software/second">Second</a><a href="/project-gallery?page=3">3</a>'
        with patch.object(client, "_get_text", return_value=html) as get_text:
            page = client.get_hackathon_projects_page("sample", page=2)
        self.assertEqual(page.page, 2)
        self.assertEqual(page.total_pages, 3)
        self.assertEqual(
            page.project_urls,
            ["https://devpost.com/software/first", "https://devpost.com/software/second"],
        )
        get_text.assert_called_once_with("https://sample.devpost.com/project-gallery?page=2")

    def test_get_hackathon_projects_page_rejects_non_devpost_host(self) -> None:
        with self.assertRaises(DevpostAPIError):
            DevpostClient().get_hackathon_projects_page("https://example.com")

    def test_list_hackathon_project_urls_returns_single_page_urls(self) -> None:
        client = DevpostClient()
        page = HackathonProjectsPage("https://sample.devpost.com", 1, 1, ["one", "two"])
        with patch.object(client, "get_hackathon_projects_page", return_value=page) as get_page:
            self.assertEqual(client.list_hackathon_project_urls("sample"), ["one", "two"])
        get_page.assert_called_once_with("sample", page=1)

    def test_list_hackathon_project_urls_propagates_page_error(self) -> None:
        client = DevpostClient()
        with patch.object(
            client, "get_hackathon_projects_page", side_effect=DevpostAPIError("offline")
        ):
            with self.assertRaisesRegex(DevpostAPIError, "offline"):
                client.list_hackathon_project_urls("sample")

    def test_scout_hackathon_projects_fetches_projects(self) -> None:
        client = DevpostClient(max_workers=1)
        project = ProjectDetails("https://devpost.com/software/one", "one", "One")
        with (
            patch.object(client, "list_hackathon_project_urls", return_value=["one"]) as list_urls,
            patch.object(client, "get_project", return_value=project) as get_project,
        ):
            self.assertEqual(client.scout_hackathon_projects("sample"), [project])
        list_urls.assert_called_once_with("sample", pages=1)
        get_project.assert_called_once_with("one", include_github=False, raise_on_error=True)

    def test_scout_hackathon_projects_propagates_project_error(self) -> None:
        client = DevpostClient(max_workers=1)
        with (
            patch.object(client, "list_hackathon_project_urls", return_value=["one"]),
            patch.object(client, "get_project", side_effect=DevpostAPIError("missing")),
        ):
            with self.assertRaisesRegex(DevpostAPIError, "missing"):
                client.scout_hackathon_projects("sample")

    def test_get_projects_uses_parallel_workers_and_preserves_input_order(self) -> None:
        client = DevpostClient(max_workers=2)
        barrier = threading.Barrier(2)

        def fetch(
            slug: str, include_github: bool = False, *, raise_on_error: bool = True
        ) -> ProjectDetails:
            _ = include_github, raise_on_error
            barrier.wait(timeout=2)
            return ProjectDetails(f"https://devpost.com/software/{slug}", slug, slug)

        with patch.object(client, "get_project", side_effect=fetch):
            projects = client.get_projects(["first", "second"])
        self.assertEqual([project.slug for project in projects], ["first", "second"])

    def test_get_projects_propagates_project_error(self) -> None:
        client = DevpostClient(max_workers=1)
        with patch.object(client, "get_project", side_effect=DevpostAPIError("missing")):
            with self.assertRaisesRegex(DevpostAPIError, "missing"):
                client.get_projects(["missing"])

    def test_get_github_repo_parses_response(self) -> None:
        client = DevpostClient()
        payload = {
            "owner": {"login": "octo"},
            "name": "sample",
            "full_name": "octo/sample",
            "html_url": "https://github.com/octo/sample",
        }
        with patch.object(client, "_get_json", return_value=payload) as get_json:
            repo = client.get_github_repo("octo/sample")
        self.assertEqual(
            repo, GitHubRepo("octo", "sample", "octo/sample", "https://github.com/octo/sample")
        )
        get_json.assert_called_once_with("https://api.github.com/repos/octo/sample", github=True)

    def test_get_github_repo_rejects_invalid_identifier(self) -> None:
        with self.assertRaises(GitHubResolutionError):
            DevpostClient().get_github_repo("not-a-repo")

    def test_get_github_repos_deduplicates_inputs_and_results(self) -> None:
        client = DevpostClient(max_workers=1)
        repo = GitHubRepo("octo", "sample", "octo/sample", "https://github.com/octo/sample")
        with patch.object(client, "get_github_repo", return_value=repo) as get_repo:
            repos = client.get_github_repos(["octo/sample", "octo/sample"])
        self.assertEqual(repos, [repo])
        get_repo.assert_called_once_with("octo/sample")

    def test_get_github_repos_propagates_repo_error(self) -> None:
        client = DevpostClient(max_workers=1)
        with patch.object(client, "get_github_repo", side_effect=DevpostAPIError("not found")):
            with self.assertRaisesRegex(DevpostAPIError, "not found"):
                client.get_github_repos(["octo/missing"])


if __name__ == "__main__":
    unittest.main()
