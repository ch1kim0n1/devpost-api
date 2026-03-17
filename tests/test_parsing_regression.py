from __future__ import annotations

import unittest
from pathlib import Path

from devpost_api.parsing import parse_hackathon_gallery_page, parse_project_details


def _read_fixture(name: str) -> str:
    fixture_path = Path(__file__).with_name(name)
    return fixture_path.read_text(encoding="utf-8")


class ParsingRegressionTests(unittest.TestCase):
    def test_parse_project_details_handles_minimal_markup(self) -> None:
        html = _read_fixture("fixture_project_minimal.html")
        details = parse_project_details("https://devpost.com/software/minimal-app", html)

        self.assertEqual(details.slug, "minimal-app")
        self.assertEqual(details.name, "Minimal App")
        self.assertEqual(details.description, "Bare minimum markup.")
        self.assertIn("https://github.com/acme/minimal-app", details.github_urls)
        self.assertNotIn("https://github.com/acme", details.github_urls)

    def test_parse_project_details_normalizes_relative_links(self) -> None:
        html = _read_fixture("fixture_project_relative.html")
        details = parse_project_details("https://devpost.com/software/relative-links", html)

        self.assertEqual(details.name, "Relative Links")
        self.assertEqual(details.hero_image, "https://devpost.com/assets/cover.png")
        self.assertIn("https://github.com/example/relative-repo", details.github_urls)

    def test_parse_hackathon_gallery_handles_relative_and_duplicate_links(self) -> None:
        html = _read_fixture("fixture_gallery_edge.html")
        page = parse_hackathon_gallery_page("treehacks-2025", page=1, html=html)

        self.assertEqual(page.total_pages, 6)
        self.assertEqual(
            page.project_urls,
            [
                "https://devpost.com/software/edge-one",
                "https://devpost.com/software/edge-two",
                "https://devpost.com/software/edge-three",
            ],
        )


if __name__ == "__main__":
    unittest.main()
