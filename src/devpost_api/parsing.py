"""HTML and URL parsing helpers."""

from __future__ import annotations

import re
from collections.abc import Iterable
from html.parser import HTMLParser
from urllib.parse import ParseResult, urlparse

from .exceptions import GitHubResolutionError
from .models import ExternalLink, HackathonProjectsPage, ProjectDetails

DEVPOST_PROJECT_PREFIX = "https://devpost.com/software/"
DEVPOST_DOMAIN = "devpost.com"
_GITHUB_HREF_RE = re.compile(
    r"""href=["'](https?://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[^\s"'<>]*)?)["']"""
)
_SOFTWARE_ID_RE = re.compile(r"software_id=(\d+)")
_PROJECT_LINK_RE = re.compile(r"""href=["'](https?://devpost\.com/software/[A-Za-z0-9_.-]+(?:/[^\s"'<>]*)?)["']""")
_GALLERY_PAGE_RE = re.compile(r"project-gallery\?page=(\d+)")


def to_project_url(slug_or_url: str) -> str:
    """Normalize a project slug/path/url to an absolute Devpost project URL."""
    value = slug_or_url.strip()
    if not value:
        raise ValueError("slug_or_url cannot be empty")

    parsed = urlparse(value)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return value

    cleaned = value.strip("/")
    if cleaned.startswith("software/"):
        cleaned = cleaned.split("/", 1)[1]
    return f"{DEVPOST_PROJECT_PREFIX}{cleaned}"


def to_hackathon_url(slug_or_url: str) -> str:
    """Normalize a hackathon slug/domain/url to an absolute hackathon base URL."""
    value = slug_or_url.strip().strip("/")
    if not value:
        raise ValueError("slug_or_url cannot be empty")

    parsed = urlparse(value)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}"

    if value.endswith(f".{DEVPOST_DOMAIN}"):
        return f"https://{value}"

    if "." not in value:
        return f"https://{value}.{DEVPOST_DOMAIN}"

    return f"https://{value}"


def hackathon_gallery_url(hackathon_slug_or_url: str, page: int = 1) -> str:
    base = to_hackathon_url(hackathon_slug_or_url).rstrip("/")
    if page <= 1:
        return f"{base}/project-gallery"
    return f"{base}/project-gallery?page={page}"


def parse_hackathon_gallery_page(hackathon_url: str, page: int, html: str) -> HackathonProjectsPage:
    project_urls = list(_unique(match.group(1).rstrip(").,;") for match in _PROJECT_LINK_RE.finditer(html)))
    page_nums = [int(match.group(1)) for match in _GALLERY_PAGE_RE.finditer(html)]
    total_pages = max(page_nums) if page_nums else max(1, page)
    return HackathonProjectsPage(
        hackathon_url=to_hackathon_url(hackathon_url),
        page=page,
        total_pages=total_pages,
        project_urls=project_urls,
    )


def slug_from_project_url(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path.strip("/")
    if path.startswith("software/"):
        return path.split("/", 1)[1]
    return path


def github_owner_repo(url_or_owner_repo: str) -> tuple[str, str]:
    """Return (owner, repo) from a GitHub URL or owner/repo string."""
    value = url_or_owner_repo.strip()
    if not value:
        raise GitHubResolutionError("Empty GitHub identifier")

    if value.count("/") == 1 and "://" not in value:
        owner, repo = value.split("/", 1)
        repo = repo[:-4] if repo.endswith(".git") else repo
        if owner and repo:
            return owner, repo

    parsed = urlparse(value)
    if parsed.netloc and parsed.netloc.lower().endswith("github.com"):
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2:
            owner = parts[0]
            repo = parts[1]
            repo = repo[:-4] if repo.endswith(".git") else repo
            if owner and repo:
                return owner, repo
    raise GitHubResolutionError(f"Cannot resolve GitHub owner/repo from: {value}")


def parse_project_details(url: str, html: str) -> ProjectDetails:
    parser = _ProjectParser()
    parser.feed(html)
    parser.close()

    software_id: int | None = None
    id_match = _SOFTWARE_ID_RE.search(html)
    if id_match:
        software_id = int(id_match.group(1))

    github_urls = list(_unique(parser.github_urls + _extract_github_urls(html)))

    return ProjectDetails(
        source_url=url,
        slug=slug_from_project_url(url),
        name=parser.name or parser.og_title or "",
        software_id=software_id,
        tagline=parser.tagline,
        description=parser.description,
        submitted_to=parser.submitted_to,
        creators=parser.creators,
        links=parser.links,
        github_urls=github_urls,
    )


def _extract_github_urls(html: str) -> list[str]:
    return list(_unique(match.group(1).rstrip(").,;") for match in _GITHUB_HREF_RE.finditer(html)))


def _unique(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        out.append(value)
    return out


class _ProjectParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.name = ""
        self.tagline: str | None = None
        self.description: str | None = None
        self.og_title = ""
        self.submitted_to: list[str] = []
        self.creators: list[str] = []
        self.links: list[ExternalLink] = []
        self.github_urls: list[str] = []

        self._in_h1 = False
        self._in_h3 = False
        self._active_link: dict[str, str] | None = None
        self._active_submission_link = False
        self._active_creator_link = False

        self._links_depth = 0
        self._submissions_depth = 0
        self._team_depth = 0

    def handle_starttag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        attrs = {k: (v or "") for k, v in attrs_list}

        if self._links_depth:
            self._links_depth += 1
        if self._submissions_depth:
            self._submissions_depth += 1
        if self._team_depth:
            self._team_depth += 1

        if tag == "meta":
            self._parse_meta(attrs)
            return

        if tag == "h1" and not self.name:
            self._in_h1 = True
        if tag == "h3" and self.tagline is None:
            self._in_h3 = True

        class_value = attrs.get("class", "")
        element_id = attrs.get("id", "")

        if tag == "nav" and "app-links" in class_value:
            self._links_depth = 1
        if element_id == "submissions":
            self._submissions_depth = 1
        if element_id == "app-team":
            self._team_depth = 1

        href = attrs.get("href")
        if tag == "a" and href:
            if self._links_depth:
                self._active_link = {"href": href, "text": ""}
            if self._submissions_depth:
                self._active_submission_link = True
            if self._team_depth and "user-profile-link" in class_value:
                self._active_creator_link = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "h1":
            self._in_h1 = False
        if tag == "h3":
            self._in_h3 = False
        if tag == "a":
            self._finalize_link()
            self._active_submission_link = False
            self._active_creator_link = False

        if self._links_depth:
            self._links_depth -= 1
        if self._submissions_depth:
            self._submissions_depth -= 1
        if self._team_depth:
            self._team_depth -= 1

    def handle_data(self, data: str) -> None:
        text = " ".join(data.split())
        if not text:
            return

        if self._in_h1 and not self.name:
            self.name = text
        elif self._in_h3 and self.tagline is None:
            self.tagline = text

        if self._active_link is not None:
            current = self._active_link.get("text", "")
            self._active_link["text"] = f"{current} {text}".strip()

        if self._active_submission_link:
            if text not in self.submitted_to:
                self.submitted_to.append(text)

        if self._active_creator_link:
            if text not in self.creators:
                self.creators.append(text)

    def _parse_meta(self, attrs: dict[str, str]) -> None:
        prop = attrs.get("property", "")
        content = attrs.get("content", "")
        if prop == "og:title" and content:
            self.og_title = content.removesuffix(" - Devpost")
        if prop == "og:description" and content and self.description is None:
            self.description = content

    def _finalize_link(self) -> None:
        if self._active_link is None:
            return

        href = self._active_link.get("href", "").strip()
        label = self._active_link.get("text", "").strip() or None
        self._active_link = None

        if not href:
            return
        parsed: ParseResult = urlparse(href)
        domain = parsed.netloc.lower().replace("www.", "") if parsed.netloc else None
        is_github = bool(domain and domain.endswith("github.com"))
        link = ExternalLink(url=href, label=label, domain=domain, is_github=is_github)
        if all(existing.url != link.url for existing in self.links):
            self.links.append(link)
        if is_github and href not in self.github_urls:
            self.github_urls.append(href)
