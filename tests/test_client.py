from __future__ import annotations

import unittest
from unittest.mock import patch

from devpost_api.client import DevpostClient, _build_url
from devpost_api.exceptions import DevpostAPIError
from devpost_api.models import HackathonProjectsPage, ProjectDetails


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


class ClientTests(unittest.TestCase):
    def test_list_hackathon_project_urls_deduplicates_across_pages_in_order(self) -> None:
        client = DevpostClient()
        pages = [
            HackathonProjectsPage("https://devpost.com/hackathons/demo", 1, 2, ["a", "b"]),
            HackathonProjectsPage("https://devpost.com/hackathons/demo", 2, 2, ["b", "c", "a", "d"]),
        ]
        with patch.object(client, "get_hackathon_projects_page", side_effect=pages):
            urls = client.list_hackathon_project_urls("demo", pages=2)
        self.assertEqual(urls, ["a", "b", "c", "d"])

    def test_build_url_without_params(self) -> None:
        self.assertEqual(_build_url("https://example.com"), "https://example.com")

    def test_build_url_with_params(self) -> None:
        url = _build_url("https://example.com", {"page": 2, "query": "foo"})
        self.assertTrue(url.startswith("https://example.com?"))
        self.assertIn("page=2", url)
        self.assertIn("query=foo", url)

    def test_build_url_existing_query(self) -> None:
        url = _build_url("https://example.com?x=1", {"page": 2})
        self.assertEqual(url, "https://example.com?x=1&page=2")

    def test_iter_software_stops_on_empty_page(self) -> None:
        client = DevpostClient()
        side_effect = [
            _FakeResponse('{"software": [{"id": 1, "name": "A", "slug": "a", "url": "https://devpost.com/software/a"}]}'),
            _FakeResponse('{"software": []}'),
        ]
        with patch("devpost_api.client.urlopen", side_effect=side_effect):
            items = list(client.iter_software(query="ai"))
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].name, "A")

    def test_collect_projects_returns_failures_without_raising(self) -> None:
        client = DevpostClient(max_workers=1)

        def fake_get_project(slug: str, include_github: bool = False, *, raise_on_error: bool = True):
            _ = include_github, raise_on_error
            if slug == "bad":
                raise DevpostAPIError("boom")
            return ProjectDetails(
                source_url=f"https://devpost.com/software/{slug}",
                slug=slug,
                name=slug,
            )

        with patch.object(client, "get_project", side_effect=fake_get_project):
            result = client.collect_projects(["ok", "bad"])
        self.assertEqual(len(result.projects), 1)
        self.assertEqual(len(result.failures), 1)


if __name__ == "__main__":
    unittest.main()
