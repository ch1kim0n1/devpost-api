"""Project-specific exception hierarchy."""

from __future__ import annotations


class DevpostAPIError(Exception):
    """Base error for this package."""


class HTTPStatusError(DevpostAPIError):
    """Raised when an HTTP request returns a non-success status."""

    def __init__(
        self,
        url: str,
        status_code: int,
        message: str | None = None,
        *,
        body: str | None = None,
    ) -> None:
        self.url = url
        self.status_code = status_code
        self.message = message or "Request failed"
        self.body = body
        super().__init__(f"{self.message} ({self.status_code}) for {self.url}")


class ParseError(DevpostAPIError):
    """Raised when expected data cannot be parsed from a response."""


class GitHubResolutionError(DevpostAPIError):
    """Raised when a GitHub repo URL cannot be resolved into owner/repo."""


class RateLimitError(HTTPStatusError):
    """Raised when the upstream returns HTTP 429 and retry budget is exhausted."""

    def __init__(
        self,
        url: str,
        *,
        retry_after_seconds: float | None = None,
        body: str | None = None,
    ) -> None:
        self.retry_after_seconds = retry_after_seconds
        detail = "Rate limited"
        if retry_after_seconds is not None:
            detail = f"{detail}; retry after {retry_after_seconds:.2f}s"
        super().__init__(url, 429, message=detail, body=body)
