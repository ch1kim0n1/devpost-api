"""Small CLI for the devpost-api-lite package."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, is_dataclass
from typing import Any

from .client import DevpostClient, RetryConfig
from .exceptions import DevpostAPIError


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    retry_config = RetryConfig(
        max_attempts=args.retries,
        backoff_factor=args.backoff,
        max_backoff=args.max_backoff,
        jitter=args.jitter,
    )
    client = DevpostClient(
        timeout=args.timeout,
        github_token=args.github_token,
        retry_config=retry_config,
        max_workers=args.workers,
        min_request_interval=args.min_interval,
        cache_ttl=args.cache_ttl,
    )

    payload: Any
    try:
        if args.command == "software":
            payload = client.list_software(page=args.page, query=args.query)
        elif args.command == "users":
            payload = client.list_users(page=args.page)
        elif args.command == "hackathons":
            payload = client.list_hackathons(page=args.page, status=args.status)
        elif args.command == "project":
            payload = client.get_project(
                args.slug_or_url,
                include_github=args.with_github,
                raise_on_error=not args.best_effort,
            )
        elif args.command == "hackathon-projects":
            payload = client.list_hackathon_project_urls(args.hackathon, pages=args.pages)
        elif args.command == "scout":
            payload = client.scout_hackathon_projects(
                args.hackathon,
                pages=args.pages,
                include_github=args.with_github,
                raise_on_error=not args.best_effort,
            )
        elif args.command == "github":
            payload = client.get_github_repo(args.repo)
        else:
            parser.print_help()
            return 1
    except DevpostAPIError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    print(json.dumps(_jsonable(payload), ensure_ascii=False, indent=2))
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="devpost-api", description="Lightweight Devpost wrapper CLI")
    parser.add_argument("--timeout", type=float, default=15.0, help="HTTP timeout in seconds")
    parser.add_argument("--github-token", default=None, help="Optional GitHub token for higher rate limits")
    parser.add_argument("--retries", type=int, default=4, help="Maximum retry attempts for transient failures")
    parser.add_argument("--backoff", type=float, default=0.5, help="Backoff factor for retries")
    parser.add_argument("--max-backoff", type=float, default=8.0, help="Maximum retry backoff in seconds")
    parser.add_argument("--jitter", type=float, default=0.25, help="Retry jitter in seconds")
    parser.add_argument("--workers", type=int, default=8, help="Parallel workers for bulk operations")
    parser.add_argument(
        "--min-interval",
        type=float,
        default=0.0,
        help="Global minimum interval between outbound requests in seconds",
    )
    parser.add_argument(
        "--cache-ttl",
        type=float,
        default=0.0,
        help="In-memory cache TTL for GET requests in seconds",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    software = subparsers.add_parser("software", help="List software entries")
    software.add_argument("--page", type=int, default=1)
    software.add_argument("--query", default=None)

    users = subparsers.add_parser("users", help="List users")
    users.add_argument("--page", type=int, default=1)

    hackathons = subparsers.add_parser("hackathons", help="List hackathons")
    hackathons.add_argument("--page", type=int, default=1)
    hackathons.add_argument("--status", default=None, help="Example: open")

    project = subparsers.add_parser("project", help="Fetch project details from a Devpost project page")
    project.add_argument("slug_or_url", help="Project slug, /software/... path, or full URL")
    project.add_argument("--with-github", action="store_true", help="Fetch GitHub metadata for linked repos")
    project.add_argument(
        "--best-effort",
        action="store_true",
        help="Skip project-level GitHub failures instead of failing the command",
    )

    hackathon_projects = subparsers.add_parser(
        "hackathon-projects",
        help="List project URLs from a hackathon project gallery",
    )
    hackathon_projects.add_argument(
        "hackathon",
        help="Hackathon slug/domain/url, e.g. treehacks-2025 or https://treehacks-2025.devpost.com",
    )
    hackathon_projects.add_argument(
        "--pages",
        type=_pages_type,
        default=1,
        help="Number of gallery pages to scan; use 'all' to scan all pages",
    )

    scout = subparsers.add_parser(
        "scout",
        help="Fetch full project details from a hackathon gallery",
    )
    scout.add_argument(
        "hackathon",
        help="Hackathon slug/domain/url, e.g. treehacks-2025 or https://treehacks-2025.devpost.com",
    )
    scout.add_argument(
        "--pages",
        type=_pages_type,
        default=1,
        help="Number of gallery pages to scan; use 'all' to scan all pages",
    )
    scout.add_argument("--with-github", action="store_true", help="Fetch GitHub metadata for linked repos")
    scout.add_argument(
        "--best-effort",
        action="store_true",
        help="Skip per-project failures and return only successful items",
    )

    github = subparsers.add_parser("github", help="Fetch one GitHub repository by URL or owner/repo")
    github.add_argument("repo")

    return parser


def _jsonable(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return {k: _jsonable(v) for k, v in asdict(value).items()}
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    return value


def _pages_type(value: str) -> int | None:
    if value.lower() == "all":
        return None
    num = int(value)
    if num < 1:
        raise argparse.ArgumentTypeError("pages must be >= 1 or 'all'")
    return num


if __name__ == "__main__":
    raise SystemExit(main())
