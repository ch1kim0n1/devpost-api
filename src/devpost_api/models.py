"""Typed models used by the Devpost API wrapper."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class SoftwareSummary:
    id: int
    name: str
    slug: str
    url: str
    tagline: str | None = None
    description: str | None = None
    publicly_visible: bool | None = None
    thumbnail: str | None = None

    @classmethod
    def from_json(cls, payload: dict[str, Any]) -> SoftwareSummary:
        return cls(
            id=int(payload.get("id", 0)),
            name=str(payload.get("name", "")),
            slug=str(payload.get("slug", "")),
            url=str(payload.get("url", "")),
            tagline=_maybe_str(payload.get("tagline")),
            description=_maybe_str(payload.get("description")),
            publicly_visible=_maybe_bool(payload.get("publicly_visible")),
            thumbnail=_maybe_str(payload.get("thumbnail")),
        )


@dataclass
class UserSummary:
    screen_name: str
    full_name: str | None = None
    photo: str | None = None

    @classmethod
    def from_json(cls, payload: dict[str, Any]) -> UserSummary:
        return cls(
            screen_name=str(payload.get("screen_name", "")),
            full_name=_maybe_str(payload.get("full_name")),
            photo=_maybe_str(payload.get("photo")),
        )


@dataclass
class HackathonSummary:
    id: int
    title: str
    open_state: str | None = None
    url: str | None = None
    location: str | None = None
    thumbnail_url: str | None = None
    submission_period_dates: str | None = None
    registrations_count: int | None = None
    prize_amount: str | None = None
    themes: list[str] = field(default_factory=list)

    @classmethod
    def from_json(cls, payload: dict[str, Any]) -> HackathonSummary:
        location_payload = payload.get("displayed_location")
        location = None
        if isinstance(location_payload, dict):
            value = location_payload.get("location")
            if isinstance(value, str):
                location = value

        return cls(
            id=int(payload.get("id", 0)),
            title=str(payload.get("title", "")),
            open_state=_maybe_str(payload.get("open_state")),
            url=_maybe_str(payload.get("url")),
            location=location,
            thumbnail_url=_maybe_str(payload.get("thumbnail_url")),
            submission_period_dates=_maybe_str(payload.get("submission_period_dates")),
            registrations_count=_maybe_int(payload.get("registrations_count")),
            prize_amount=_maybe_str(payload.get("prize_amount")),
            themes=_parse_theme_names(payload.get("themes")),
        )


@dataclass
class HackathonProjectsPage:
    hackathon_url: str
    page: int
    total_pages: int
    project_urls: list[str] = field(default_factory=list)


@dataclass
class ExternalLink:
    url: str
    label: str | None = None
    domain: str | None = None
    is_github: bool = False


@dataclass
class CreatorProfile:
    name: str
    profile_url: str | None = None
    photo: str | None = None


@dataclass
class GitHubRepo:
    owner: str
    name: str
    full_name: str
    html_url: str
    description: str | None = None
    stargazers_count: int | None = None
    forks_count: int | None = None
    open_issues_count: int | None = None
    language: str | None = None
    license_name: str | None = None
    default_branch: str | None = None
    updated_at: str | None = None

    @classmethod
    def from_json(cls, payload: dict[str, Any]) -> GitHubRepo:
        owner_name = ""
        owner_payload = payload.get("owner")
        if isinstance(owner_payload, dict):
            login = owner_payload.get("login")
            if isinstance(login, str):
                owner_name = login
        full_name = str(payload.get("full_name", ""))
        repo_name = str(payload.get("name", ""))
        if not owner_name and "/" in full_name:
            owner_name = full_name.split("/", 1)[0]
        license_name = None
        license_payload = payload.get("license")
        if isinstance(license_payload, dict):
            license_value = license_payload.get("name")
            if isinstance(license_value, str):
                license_name = license_value

        return cls(
            owner=owner_name,
            name=repo_name,
            full_name=full_name,
            html_url=str(payload.get("html_url", "")),
            description=_maybe_str(payload.get("description")),
            stargazers_count=_maybe_int(payload.get("stargazers_count")),
            forks_count=_maybe_int(payload.get("forks_count")),
            open_issues_count=_maybe_int(payload.get("open_issues_count")),
            language=_maybe_str(payload.get("language")),
            license_name=license_name,
            default_branch=_maybe_str(payload.get("default_branch")),
            updated_at=_maybe_str(payload.get("updated_at")),
        )


@dataclass
class ProjectDetails:
    source_url: str
    slug: str
    name: str
    software_id: int | None = None
    tagline: str | None = None
    description: str | None = None
    hero_image: str | None = None
    image_urls: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    submitted_to: list[str] = field(default_factory=list)
    creators: list[str] = field(default_factory=list)
    creator_profiles: list[CreatorProfile] = field(default_factory=list)
    links: list[ExternalLink] = field(default_factory=list)
    github_urls: list[str] = field(default_factory=list)
    github_repos: list[GitHubRepo] = field(default_factory=list)


def _maybe_str(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _maybe_bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _maybe_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _parse_theme_names(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []

    names: list[str] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if isinstance(name, str) and name and name not in names:
            names.append(name)
    return names
