"""Public client interface for Devpost and optional GitHub enrichment."""

from __future__ import annotations

import json
import random
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import suppress
from dataclasses import asdict, dataclass, is_dataclass
from datetime import datetime, timezone
from email.message import Message
from email.utils import parsedate_to_datetime
from typing import Any, cast
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from ._meta import default_user_agent
from .exceptions import DevpostAPIError, HTTPStatusError, ParseError, RateLimitError
from .models import (
    GitHubRepo,
    HackathonProjectsPage,
    HackathonSummary,
    ProjectDetails,
    SoftwareSummary,
    UserSummary,
)
from .parsing import (
    github_owner_repo,
    hackathon_gallery_url,
    parse_hackathon_gallery_page,
    parse_project_details,
    to_project_url,
)

DEVPOST_SOFTWARE_API = "https://api.devpost.com/software"
DEVPOST_USERS_API = "https://api.devpost.com/users"
DEVPOST_HACKATHONS_API = "https://devpost.com/api/hackathons"
GITHUB_REPO_API = "https://api.github.com/repos/{owner}/{repo}"


@dataclass(frozen=True)
class RetryConfig:
    """Retry behavior for HTTP and transient network failures."""

    max_attempts: int = 4
    backoff_factor: float = 0.5
    max_backoff: float = 8.0
    jitter: float = 0.25
    retry_status_codes: tuple[int, ...] = (429, 500, 502, 503, 504)
    retry_on_network_error: bool = True
    retry_methods: tuple[str, ...] = ("GET",)

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if self.backoff_factor < 0:
            raise ValueError("backoff_factor must be >= 0")
        if self.max_backoff < 0:
            raise ValueError("max_backoff must be >= 0")
        if self.jitter < 0:
            raise ValueError("jitter must be >= 0")


@dataclass
class _CacheEntry:
    body: str
    expires_at: float


@dataclass(frozen=True)
class BatchFailure:
    """Failure item for best-effort batch operations."""

    input_value: str
    error: str


@dataclass(frozen=True)
class ProjectBatchResult:
    """Result payload for batch project fetches."""

    projects: list[ProjectDetails]
    failures: list[BatchFailure]


@dataclass(frozen=True)
class GitHubRepoBatchResult:
    """Result payload for batch GitHub repo fetches."""

    repos: list[GitHubRepo]
    failures: list[BatchFailure]


class DevpostClient:
    """Lightweight client with zero runtime dependencies."""

    def __init__(
        self,
        timeout: float = 15.0,
        user_agent: str | None = None,
        github_token: str | None = None,
        retry_config: RetryConfig | None = None,
        max_workers: int = 8,
        min_request_interval: float = 0.0,
        cache_ttl: float = 0.0,
        cache_max_entries: int = 512,
    ) -> None:
        if timeout <= 0:
            raise ValueError("timeout must be > 0")
        if max_workers < 1:
            raise ValueError("max_workers must be >= 1")
        if min_request_interval < 0:
            raise ValueError("min_request_interval must be >= 0")
        if cache_ttl < 0:
            raise ValueError("cache_ttl must be >= 0")
        if cache_max_entries < 1:
            raise ValueError("cache_max_entries must be >= 1")

        self.timeout = timeout
        self.user_agent = user_agent or default_user_agent()
        self.github_token = github_token
        self.retry_config = retry_config or RetryConfig()
        self.max_workers = max_workers
        self.min_request_interval = min_request_interval
        self.cache_ttl = cache_ttl
        self.cache_max_entries = cache_max_entries

        self._throttle_lock = threading.Lock()
        self._last_request_at = 0.0
        self._cache_lock = threading.Lock()
        self._cache: OrderedDict[str, _CacheEntry] = OrderedDict()

    def list_software(self, page: int = 1, query: str | None = None) -> list[SoftwareSummary]:
        params: dict[str, Any] = {"page": page}
        if query:
            params["query"] = query
        payload = self._get_json(DEVPOST_SOFTWARE_API, params=params)
        software_payload = _require_list(payload, "software", DEVPOST_SOFTWARE_API)
        return [SoftwareSummary.from_json(item) for item in software_payload if isinstance(item, dict)]

    def list_users(self, page: int = 1) -> list[UserSummary]:
        payload = self._get_json(DEVPOST_USERS_API, params={"page": page})
        users_payload = _require_list(payload, "users", DEVPOST_USERS_API)
        return [UserSummary.from_json(item) for item in users_payload if isinstance(item, dict)]

    def list_hackathons(
        self,
        page: int = 1,
        status: str | None = None,
    ) -> list[HackathonSummary]:
        params: dict[str, Any] = {"page": page}
        if status:
            params["status[]"] = status
        payload = self._get_json(DEVPOST_HACKATHONS_API, params=params)
        hackathons_payload = _require_list(payload, "hackathons", DEVPOST_HACKATHONS_API)
        return [
            HackathonSummary.from_json(item)
            for item in hackathons_payload
            if isinstance(item, dict)
        ]

    def iter_software(
        self,
        *,
        query: str | None = None,
        start_page: int = 1,
        max_pages: int | None = None,
    ) -> Iterable[SoftwareSummary]:
        page = max(1, start_page)
        pages_seen = 0
        while True:
            items = self.list_software(page=page, query=query)
            if not items:
                return
            yield from items
            page += 1
            pages_seen += 1
            if max_pages is not None and pages_seen >= max_pages:
                return

    def iter_users(
        self,
        *,
        start_page: int = 1,
        max_pages: int | None = None,
    ) -> Iterable[UserSummary]:
        page = max(1, start_page)
        pages_seen = 0
        while True:
            items = self.list_users(page=page)
            if not items:
                return
            yield from items
            page += 1
            pages_seen += 1
            if max_pages is not None and pages_seen >= max_pages:
                return

    def iter_hackathons(
        self,
        *,
        status: str | None = None,
        start_page: int = 1,
        max_pages: int | None = None,
    ) -> Iterable[HackathonSummary]:
        page = max(1, start_page)
        pages_seen = 0
        while True:
            items = self.list_hackathons(page=page, status=status)
            if not items:
                return
            yield from items
            page += 1
            pages_seen += 1
            if max_pages is not None and pages_seen >= max_pages:
                return

    def get_project(
        self,
        slug_or_url: str,
        include_github: bool = False,
        *,
        raise_on_error: bool = True,
        strict: bool = False,
    ) -> ProjectDetails:
        try:
            url = to_project_url(slug_or_url)
        except ValueError as exc:
            raise DevpostAPIError(str(exc)) from exc
        html = self._get_text(url)
        project = parse_project_details(url, html, strict=strict)
        if include_github:
            project.github_repos = self.get_github_repos(
                project.github_urls,
                raise_on_error=raise_on_error,
            )
        return project

    def get_hackathon_projects_page(
        self,
        hackathon_slug_or_url: str,
        page: int = 1,
    ) -> HackathonProjectsPage:
        try:
            url = hackathon_gallery_url(hackathon_slug_or_url, page=page)
        except ValueError as exc:
            raise DevpostAPIError(str(exc)) from exc
        html = self._get_text(url)
        return parse_hackathon_gallery_page(hackathon_slug_or_url, page=page, html=html)

    def list_hackathon_project_urls(
        self,
        hackathon_slug_or_url: str,
        pages: int | None = 1,
    ) -> list[str]:
        first = self.get_hackathon_projects_page(hackathon_slug_or_url, page=1)
        max_pages = first.total_pages if pages is None else max(1, pages)
        urls = list(first.project_urls)
        seen = set(urls)
        for page in range(2, max_pages + 1):
            batch = self.get_hackathon_projects_page(hackathon_slug_or_url, page=page)
            for url in batch.project_urls:
                if url not in seen:
                    seen.add(url)
                    urls.append(url)
        return urls

    def scout_hackathon_projects(
        self,
        hackathon_slug_or_url: str,
        pages: int | None = 1,
        include_github: bool = False,
        *,
        raise_on_error: bool = True,
    ) -> list[ProjectDetails]:
        urls = self.list_hackathon_project_urls(hackathon_slug_or_url, pages=pages)
        return self._parallel_map(
            urls,
            lambda project_url: self.get_project(
                project_url,
                include_github=include_github,
                raise_on_error=raise_on_error,
            ),
            raise_on_error=raise_on_error,
        )

    def scout_hackathon_projects_report(
        self,
        hackathon_slug_or_url: str,
        pages: int | None = 1,
        include_github: bool = False,
    ) -> ProjectBatchResult:
        """Best-effort scout that reports per-project failures instead of dropping them."""
        urls = self.list_hackathon_project_urls(hackathon_slug_or_url, pages=pages)
        projects, failures = self._parallel_map_collect(
            urls,
            lambda project_url: self.get_project(
                project_url,
                include_github=include_github,
                raise_on_error=False,
            ),
        )
        return ProjectBatchResult(projects=projects, failures=failures)

    def get_projects(
        self,
        slugs_or_urls: Iterable[str],
        include_github: bool = False,
        *,
        raise_on_error: bool = True,
    ) -> list[ProjectDetails]:
        ordered_urls = _unique_preserve_order(slugs_or_urls)
        return self._parallel_map(
            ordered_urls,
            lambda project_url: self.get_project(
                project_url,
                include_github=include_github,
                raise_on_error=raise_on_error,
            ),
            raise_on_error=raise_on_error,
        )

    def collect_projects(
        self,
        slugs_or_urls: Iterable[str],
        include_github: bool = False,
    ) -> ProjectBatchResult:
        ordered_urls = _unique_preserve_order(slugs_or_urls)
        if not ordered_urls:
            return ProjectBatchResult(projects=[], failures=[])

        projects: list[ProjectDetails] = []
        failures: list[BatchFailure] = []

        def mapper(project_url: str) -> ProjectDetails:
            return self.get_project(
                project_url,
                include_github=include_github,
                raise_on_error=False,
            )

        if self.max_workers <= 1 or len(ordered_urls) <= 1:
            for project_url in ordered_urls:
                try:
                    projects.append(mapper(project_url))
                except DevpostAPIError as exc:
                    failures.append(BatchFailure(input_value=project_url, error=str(exc)))
            return ProjectBatchResult(projects=projects, failures=failures)

        workers = min(self.max_workers, len(ordered_urls))
        result_by_idx: list[ProjectDetails | None] = [None] * len(ordered_urls)
        with ThreadPoolExecutor(max_workers=workers) as executor:
            future_to_item = {
                executor.submit(mapper, project_url): (idx, project_url)
                for idx, project_url in enumerate(ordered_urls)
            }
            for future in as_completed(future_to_item):
                idx, project_url = future_to_item[future]
                try:
                    result_by_idx[idx] = future.result()
                except DevpostAPIError as exc:
                    failures.append(BatchFailure(input_value=project_url, error=str(exc)))

        projects = [item for item in result_by_idx if item is not None]
        return ProjectBatchResult(projects=projects, failures=failures)

    def get_github_repo(self, url_or_owner_repo: str) -> GitHubRepo:
        owner, repo = github_owner_repo(url_or_owner_repo)
        url = GITHUB_REPO_API.format(owner=owner, repo=repo)
        payload = self._get_json(url, github=True)
        return GitHubRepo.from_json(payload)

    def get_github_repos(
        self,
        urls_or_owner_repo: list[str],
        *,
        raise_on_error: bool = True,
    ) -> list[GitHubRepo]:
        repos = self._parallel_map(
            _unique_preserve_order(urls_or_owner_repo),
            self.get_github_repo,
            raise_on_error=raise_on_error,
        )
        return self._dedupe_repos(repos)

    def collect_github_repos(
        self,
        urls_or_owner_repo: Iterable[str],
    ) -> GitHubRepoBatchResult:
        """Best-effort GitHub repo fetch that reports per-item failures."""
        repos, failures = self._parallel_map_collect(
            _unique_preserve_order(urls_or_owner_repo),
            self.get_github_repo,
        )
        return GitHubRepoBatchResult(repos=self._dedupe_repos(repos), failures=failures)

    @staticmethod
    def _dedupe_repos(repos: list[GitHubRepo]) -> list[GitHubRepo]:
        deduped: list[GitHubRepo] = []
        seen_full_names: set[str] = set()
        for repo in repos:
            if repo.full_name and repo.full_name not in seen_full_names:
                seen_full_names.add(repo.full_name)
                deduped.append(repo)
        return deduped

    def to_dict(self, value: Any) -> Any:
        """Convert models to plain dict/list primitives."""
        if is_dataclass(value) and not isinstance(value, type):
            return asdict(value)
        if isinstance(value, list):
            return [self.to_dict(item) for item in value]
        return value

    def clear_cache(self) -> None:
        """Clear in-memory response cache."""
        with self._cache_lock:
            self._cache.clear()

    def _get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        github: bool = False,
    ) -> dict[str, Any]:
        text = self._request("GET", url, params=params, github=github)
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ParseError(f"Invalid JSON response from {url}: {exc}") from exc
        if isinstance(data, dict):
            return data
        raise ParseError(f"Expected a JSON object from {url}")

    def _get_text(self, url: str, *, params: dict[str, Any] | None = None) -> str:
        return self._request("GET", url, params=params, github=False)

    def _request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        github: bool = False,
    ) -> str:
        method = method.upper()
        final_url = _build_url(url, params=params)
        headers = {"User-Agent": self.user_agent, "Accept": "application/json" if github else "*/*"}
        if github:
            headers["Accept"] = "application/vnd.github+json"
            if self.github_token:
                headers["Authorization"] = f"Bearer {self.github_token}"

        cache_key = f"{method}:{int(github)}:{final_url}"
        cached = self._cache_get(cache_key)
        if cached is not None:
            return cached

        attempt = 1
        max_attempts = self.retry_config.max_attempts
        while True:
            self._wait_for_rate_limit()
            request = Request(final_url, method=method, headers=headers)
            try:
                with urlopen(request, timeout=self.timeout) as response:
                    raw_body = cast(bytes, response.read())
                    charset = response.headers.get_content_charset()
                    response_body = _decode_body(raw_body, charset, final_url)
                    self._cache_set(cache_key, response_body)
                    return response_body
            except HTTPError as exc:
                error_body = _read_http_error_body(exc)
                retry_after = _retry_after_from_headers(exc.headers)
                is_rate_limited = _is_rate_limit_response(exc.code, exc.headers)
                if (
                    is_rate_limited
                    and self._should_retry_rate_limit(method, attempt, max_attempts)
                ) or self._should_retry_http(method, exc.code, attempt, max_attempts):
                    self._sleep_before_retry(attempt, retry_after)
                    attempt += 1
                    continue
                if is_rate_limited:
                    raise RateLimitError(
                        final_url,
                        retry_after_seconds=retry_after,
                        body=error_body,
                    ) from exc
                message = error_body or "Request failed"
                raise HTTPStatusError(final_url, exc.code, message=message, body=error_body) from exc
            except URLError as exc:
                if self._should_retry_network(method, attempt, max_attempts):
                    self._sleep_before_retry(attempt, None)
                    attempt += 1
                    continue
                reason = getattr(exc, "reason", exc)
                raise DevpostAPIError(f"Network error for {final_url}: {reason}") from exc

    def _should_retry_http(
        self,
        method: str,
        status_code: int,
        attempt: int,
        max_attempts: int,
    ) -> bool:
        return (
            attempt < max_attempts
            and method in self.retry_config.retry_methods
            and status_code in self.retry_config.retry_status_codes
        )

    def _should_retry_rate_limit(self, method: str, attempt: int, max_attempts: int) -> bool:
        return attempt < max_attempts and method in self.retry_config.retry_methods

    def _should_retry_network(self, method: str, attempt: int, max_attempts: int) -> bool:
        return (
            attempt < max_attempts
            and method in self.retry_config.retry_methods
            and self.retry_config.retry_on_network_error
        )

    def _sleep_before_retry(self, attempt: int, retry_after: float | None) -> None:
        if retry_after is not None and retry_after > 0:
            # Bound a server-supplied Retry-After by max_backoff so a misconfigured
            # or hostile upstream cannot block the call for hours/days.
            wait_seconds = min(retry_after, self.retry_config.max_backoff)
        else:
            wait_seconds = min(
                self.retry_config.max_backoff,
                self.retry_config.backoff_factor * (2 ** (attempt - 1)),
            )
            if self.retry_config.jitter:
                wait_seconds += random.uniform(0, self.retry_config.jitter)
        if wait_seconds > 0:
            time.sleep(wait_seconds)

    def _wait_for_rate_limit(self) -> None:
        if self.min_request_interval <= 0:
            return
        with self._throttle_lock:
            now = time.monotonic()
            delta = now - self._last_request_at
            sleep_for = self.min_request_interval - delta
            if sleep_for > 0:
                time.sleep(sleep_for)
                now = time.monotonic()
            self._last_request_at = now

    def _cache_get(self, cache_key: str) -> str | None:
        if self.cache_ttl <= 0:
            return None
        now = time.monotonic()
        with self._cache_lock:
            entry = self._cache.get(cache_key)
            if entry is None:
                return None
            if entry.expires_at <= now:
                self._cache.pop(cache_key, None)
                return None
            self._cache.move_to_end(cache_key)
            return entry.body

    def _cache_set(self, cache_key: str, body: str) -> None:
        if self.cache_ttl <= 0:
            return
        with self._cache_lock:
            self._cache[cache_key] = _CacheEntry(
                body=body,
                expires_at=time.monotonic() + self.cache_ttl,
            )
            self._cache.move_to_end(cache_key)
            while len(self._cache) > self.cache_max_entries:
                self._cache.popitem(last=False)

    def _parallel_map(
        self,
        values: list[str],
        fn: Callable[[str], Any],
        *,
        raise_on_error: bool,
    ) -> list[Any]:
        if self.max_workers <= 1 or len(values) <= 1:
            output: list[Any] = []
            for value in values:
                try:
                    output.append(fn(value))
                except DevpostAPIError:
                    if raise_on_error:
                        raise
            return output

        workers = min(self.max_workers, len(values))
        results: list[Any | None] = [None] * len(values)
        with ThreadPoolExecutor(max_workers=workers) as executor:
            future_to_idx = {
                executor.submit(fn, value): idx for idx, value in enumerate(values)
            }
            for future in as_completed(future_to_idx):
                idx = future_to_idx[future]
                try:
                    results[idx] = future.result()
                except DevpostAPIError:
                    if raise_on_error:
                        for future_to_cancel in future_to_idx:
                            future_to_cancel.cancel()
                        raise
        return [result for result in results if result is not None]

    def _parallel_map_collect(
        self,
        values: list[str],
        fn: Callable[[str], Any],
    ) -> tuple[list[Any], list[BatchFailure]]:
        """Map ``fn`` over ``values`` collecting both results and per-item failures.

        Unlike ``_parallel_map`` in best-effort mode, this never silently drops a
        failed item: every failure is recorded as a :class:`BatchFailure` so callers
        can detect and report partial data.
        """
        failures: list[BatchFailure] = []
        if self.max_workers <= 1 or len(values) <= 1:
            output: list[Any] = []
            for value in values:
                try:
                    output.append(fn(value))
                except DevpostAPIError as exc:
                    failures.append(BatchFailure(input_value=value, error=str(exc)))
            return output, failures

        workers = min(self.max_workers, len(values))
        results: list[Any | None] = [None] * len(values)
        with ThreadPoolExecutor(max_workers=workers) as executor:
            future_to_idx = {
                executor.submit(fn, value): idx for idx, value in enumerate(values)
            }
            for future in as_completed(future_to_idx):
                idx = future_to_idx[future]
                try:
                    results[idx] = future.result()
                except DevpostAPIError as exc:
                    failures.append(
                        BatchFailure(input_value=values[idx], error=str(exc))
                    )
        return [result for result in results if result is not None], failures


def _require_list(payload: dict[str, Any], key: str, url: str) -> list[Any]:
    """Return ``payload[key]`` as a list, distinguishing drift from emptiness.

    A *present-but-empty* list (genuine end-of-results) returns ``[]``. A missing
    key or non-list value indicates an unexpected response shape (API drift or an
    HTML/error page served with HTTP 200) and raises :class:`ParseError` so it is
    not silently misread as "no more results".
    """
    if key not in payload:
        raise ParseError(
            f"Response from {url} is missing the expected {key!r} key; "
            "the API shape may have changed or an error page was returned."
        )
    value = payload[key]
    if not isinstance(value, list):
        raise ParseError(
            f"Response from {url} has a non-list {key!r} value "
            f"(got {type(value).__name__}); the API shape may have changed."
        )
    return value


def _build_url(base_url: str, params: dict[str, Any] | None = None) -> str:
    if not params:
        return base_url
    query = urlencode(params, doseq=True)
    separator = "&" if "?" in base_url else "?"
    return f"{base_url}{separator}{query}"


def _decode_body(raw: bytes, charset: str | None, url: str) -> str:
    """Decode a response body honoring the declared charset.

    Prefers the Content-Type charset, defaults to UTF-8, and never lets a raw
    ``UnicodeDecodeError`` escape the ``DevpostAPIError`` hierarchy: an unknown
    charset label or undecodable bytes fall back to UTF-8 with
    ``errors="replace"`` as a last resort.
    """
    _ = url  # reserved for future diagnostics; kept for a stable signature
    encoding = charset or "utf-8"
    try:
        return raw.decode(encoding)
    except LookupError:
        # Unknown/unsupported charset label declared by the server.
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw.decode("utf-8", errors="replace")
    except UnicodeDecodeError:
        if encoding.lower() not in {"utf-8", "utf8"}:
            with suppress(UnicodeDecodeError):
                return raw.decode("utf-8")
        return raw.decode("utf-8", errors="replace")


def _read_http_error_body(exc: HTTPError) -> str | None:
    with suppress(OSError, UnicodeDecodeError, AttributeError):
        return exc.read().decode("utf-8")[:400]
    return None


def _parse_retry_after_seconds(value: str | None) -> float | None:
    if not value:
        return None

    value = value.strip()
    if not value:
        return None
    try:
        delay_seconds = float(value)
        return max(0.0, delay_seconds)
    except ValueError:
        pass

    try:
        retry_at = parsedate_to_datetime(value)
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=timezone.utc)
        now = datetime.now(tz=timezone.utc)
        return max(0.0, (retry_at - now).total_seconds())
    except (ValueError, TypeError, AttributeError):
        return None


def _is_rate_limit_response(status_code: int, headers: Message) -> bool:
    """Detect a rate-limit response.

    Treats HTTP 429 as rate limiting, and also HTTP 403 when GitHub-style
    ``X-RateLimit-Remaining: 0`` (or a ``Retry-After``) header is present, since
    GitHub signals primary/secondary rate limits with 403, not only 429.
    """
    if status_code == 429:
        return True
    if status_code == 403:
        remaining = headers.get("X-RateLimit-Remaining")
        if remaining is not None and remaining.strip() == "0":
            return True
        if headers.get("Retry-After") is not None:
            return True
    return False


def _retry_after_from_headers(headers: Message) -> float | None:
    """Resolve a retry delay from ``Retry-After`` or GitHub's ``X-RateLimit-Reset``."""
    retry_after = _parse_retry_after_seconds(headers.get("Retry-After"))
    if retry_after is not None:
        return retry_after

    reset = headers.get("X-RateLimit-Reset")
    if reset:
        try:
            reset_epoch = float(reset.strip())
        except ValueError:
            return None
        now = datetime.now(tz=timezone.utc).timestamp()
        return max(0.0, reset_epoch - now)
    return None


def _unique_preserve_order(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    unique: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        unique.append(value)
    return unique
