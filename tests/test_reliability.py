from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from io import BytesIO
from unittest.mock import patch
from urllib.error import HTTPError

from devpost_api.client import DevpostClient, RetryConfig, _parse_retry_after_seconds
from devpost_api.exceptions import DevpostAPIError, RateLimitError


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


def _http_error(
    url: str, status: int, body: str = "", headers: dict[str, str] | None = None
) -> HTTPError:
    return HTTPError(url, status, "error", hdrs=headers or {}, fp=BytesIO(body.encode("utf-8")))


class ReliabilityTests(unittest.TestCase):
    def test_retry_on_503_then_success(self) -> None:
        client = DevpostClient(
            retry_config=RetryConfig(max_attempts=2, backoff_factor=0.01, jitter=0.0),
        )
        side_effect = [
            _http_error("https://api.devpost.com/users", 503, "temporary"),
            _FakeResponse('{"users": []}'),
        ]

        with patch("devpost_api.client.urlopen", side_effect=side_effect) as mocked_urlopen:
            with patch("devpost_api.client.time.sleep") as mocked_sleep:
                users = client.list_users(page=1)

        self.assertEqual(users, [])
        self.assertEqual(mocked_urlopen.call_count, 2)
        self.assertEqual(mocked_sleep.call_count, 1)

    def test_rate_limit_error_exposes_retry_after(self) -> None:
        client = DevpostClient(retry_config=RetryConfig(max_attempts=1))
        err = HTTPError(
            "https://api.devpost.com/users",
            429,
            "rate limit",
            hdrs={"Retry-After": "5"},
            fp=BytesIO(b"limited"),
        )
        with patch("devpost_api.client.urlopen", side_effect=[err]):
            with self.assertRaises(RateLimitError) as ctx:
                client.list_users(page=1)
        self.assertEqual(ctx.exception.retry_after_seconds, 5.0)

    def test_cache_reuses_response(self) -> None:
        client = DevpostClient(cache_ttl=60.0)
        with patch("devpost_api.client.urlopen", return_value=_FakeResponse('{"users": []}')) as mocked:
            users_a = client.list_users(page=1)
            users_b = client.list_users(page=1)
        self.assertEqual(users_a, [])
        self.assertEqual(users_b, [])
        self.assertEqual(mocked.call_count, 1)

    def test_parallel_map_best_effort(self) -> None:
        client = DevpostClient(max_workers=4)

        def mapper(value: str) -> int:
            if value == "x":
                raise DevpostAPIError("boom")
            return int(value)

        result = client._parallel_map(["1", "x", "3"], mapper, raise_on_error=False)
        self.assertEqual(result, [1, 3])

    def test_parse_retry_after_http_date(self) -> None:
        future = datetime.now(timezone.utc) + timedelta(seconds=10)
        value = format_datetime(future)
        seconds = _parse_retry_after_seconds(value)
        self.assertIsNotNone(seconds)
        assert seconds is not None
        self.assertGreaterEqual(seconds, 0.0)
        self.assertLessEqual(seconds, 11.0)


if __name__ == "__main__":
    unittest.main()
