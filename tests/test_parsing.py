from __future__ import annotations

import unittest

from devpost_api.parsing import (
    github_owner_repo,
    parse_hackathon_gallery_page,
    parse_project_details,
    to_hackathon_url,
    to_project_url,
)

SAMPLE_HTML = """
<html>
  <head>
    <meta property="og:title" content="Example Project - Devpost" />
    <meta property="og:description" content="An example project description." />
    <meta property="og:image" content="https://cdn.example.com/project-cover.png" />
  </head>
  <body>
    <h1>Example Project</h1>
    <h3>An example tagline.</h3>
    <div id="built-with">
      <ul>
        <li><span class="cp-tag">python</span></li>
        <li><span class="cp-tag recognized-tag"><a href="https://devpost.com/software/built-with/fastapi">fastapi</a></span></li>
      </ul>
    </div>
    <nav class="app-links section">
      <ul data-role="software-urls">
        <li>
          <a href="https://github.com/acme/example-repo"><span>github.com</span></a>
        </li>
        <li>
          <a href="https://example.com/demo"><span>demo</span></a>
        </li>
      </ul>
    </nav>
    <div id="submissions">
      <a href="https://some-hackathon.devpost.com/">Some Hackathon 2026</a>
    </div>
    <section id="app-team">
      <a class="user-profile-link" href="https://devpost.com/janedoe">
        <img src="https://cdn.example.com/jane.png" />
        Jane Doe
      </a>
    </section>
  </body>
</html>
"""

SAMPLE_GALLERY_HTML = """
<html>
  <body>
    <a class="block-wrapper-link" href="https://devpost.com/software/project-one">One</a>
    <a class="block-wrapper-link" href="https://devpost.com/software/project-two">Two</a>
    <ul class="pagination">
      <li><a href="/project-gallery?page=1">1</a></li>
      <li><a href="/project-gallery?page=2">2</a></li>
      <li><a href="/project-gallery?page=3">3</a></li>
    </ul>
  </body>
</html>
"""


class ParsingTests(unittest.TestCase):
    def test_to_project_url(self) -> None:
        self.assertEqual(
            to_project_url("my-cool-project"),
            "https://devpost.com/software/my-cool-project",
        )
        self.assertEqual(
            to_project_url("software/my-cool-project"),
            "https://devpost.com/software/my-cool-project",
        )
        self.assertEqual(
            to_project_url("https://devpost.com/software/my-cool-project"),
            "https://devpost.com/software/my-cool-project",
        )

    def test_github_owner_repo(self) -> None:
        self.assertEqual(github_owner_repo("acme/example-repo"), ("acme", "example-repo"))
        self.assertEqual(
            github_owner_repo("https://github.com/acme/example-repo"),
            ("acme", "example-repo"),
        )
        self.assertEqual(
            github_owner_repo("https://github.com/acme/example-repo/issues"),
            ("acme", "example-repo"),
        )

    def test_to_hackathon_url(self) -> None:
        self.assertEqual(
            to_hackathon_url("treehacks-2025"),
            "https://treehacks-2025.devpost.com",
        )
        self.assertEqual(
            to_hackathon_url("treehacks-2025.devpost.com"),
            "https://treehacks-2025.devpost.com",
        )
        self.assertEqual(
            to_hackathon_url("https://treehacks-2025.devpost.com/project-gallery"),
            "https://treehacks-2025.devpost.com",
        )

    def test_parse_project_details(self) -> None:
        project = parse_project_details(
            "https://devpost.com/software/example-project",
            SAMPLE_HTML,
        )
        self.assertEqual(project.slug, "example-project")
        self.assertEqual(project.name, "Example Project")
        self.assertEqual(project.tagline, "An example tagline.")
        self.assertEqual(project.description, "An example project description.")
        self.assertEqual(project.tags, ["python", "fastapi"])
        self.assertEqual(project.submitted_to, ["Some Hackathon 2026"])
        self.assertEqual(project.creators, ["Jane Doe"])
        self.assertEqual(project.hero_image, "https://cdn.example.com/project-cover.png")
        self.assertEqual(project.creator_profiles[0].profile_url, "https://devpost.com/janedoe")
        self.assertEqual(project.creator_profiles[0].photo, "https://cdn.example.com/jane.png")
        self.assertIn("https://github.com/acme/example-repo", project.github_urls)
        self.assertEqual(len(project.links), 2)

    def test_parse_hackathon_gallery_page(self) -> None:
        page = parse_hackathon_gallery_page("treehacks-2025", page=1, html=SAMPLE_GALLERY_HTML)
        self.assertEqual(page.hackathon_url, "https://treehacks-2025.devpost.com")
        self.assertEqual(page.page, 1)
        self.assertEqual(page.total_pages, 3)
        self.assertEqual(
            page.project_urls,
            [
                "https://devpost.com/software/project-one",
                "https://devpost.com/software/project-two",
            ],
        )


if __name__ == "__main__":
    unittest.main()
