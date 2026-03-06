from __future__ import annotations

import unittest

from devpost_api.client import _build_url


class ClientTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
