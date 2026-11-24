"""DeepSeek's standalone Search and Fetch APIs."""

from __future__ import annotations

import json

import pytest

from agentevo.deepseek_research import (
    DeepSeekFetchBackend,
    DeepSeekSearchBackend,
)


class _Response:
    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._payload


def test_search_uses_real_api_fields_and_returns_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    seen: dict = {}

    def post(url, **kwargs):
        seen["url"] = url
        seen.update(kwargs)
        return _Response(
            {
                "results": [{
                    "rerank_score": 2.7,
                    "title": "Official result",
                    "url": "https://example.com/news",
                    "snippet": "short snippet",
                    "summary": "longer model-facing summary",
                    "content": "# Full page\nBody text.",
                    "site_name": "Example",
                    "site_icon": None,
                    "date": "2026-11-24T00:00:00+00:00",
                    "authority": 4,
                }]
            }
        )

    monkeypatch.setattr(httpx, "post", post)
    backend = DeepSeekSearchBackend(api_key="secret", timeout=12)
    hits = backend.search("HKUST AI news", limit=3)

    assert seen["url"] == "https://api.deepseek.com/v1/tools/search"
    assert seen["headers"]["Authorization"] == "Bearer secret"
    assert seen["json"] == {
        "query": "HKUST AI news",
        "count": 3,
        "need_content": True,
    }
    assert seen["timeout"] == 12
    assert hits[0].title == "Official result"
    assert hits[0].url == "https://example.com/news"
    assert hits[0].summary == "longer model-facing summary"
    assert hits[0].content == "# Full page\nBody text."
    assert hits[0].date == "2026-11-24T00:00:00+00:00"
    assert hits[0].authority == 4


def test_search_caches_identical_queries(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    calls = {"count": 0}

    def post(url, **kwargs):
        calls["count"] += 1
        return _Response({"results": []})

    monkeypatch.setattr(httpx, "post", post)
    backend = DeepSeekSearchBackend(api_key="secret")
    assert backend.search("same query", limit=2) == []
    assert backend.search("same query", limit=2) == []
    assert calls["count"] == 1


def test_search_bounds_long_queries_to_the_api_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    seen: dict = {}

    def post(url, **kwargs):
        seen.update(kwargs["json"])
        return _Response({"results": []})

    monkeypatch.setattr(httpx, "post", post)
    DeepSeekSearchBackend(api_key="secret").search("word " * 100, limit=1)
    assert len(seen["query"]) <= 128


def test_fetch_returns_bounded_markdown(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    seen: dict = {}

    def post(url, **kwargs):
        seen["url"] = url
        seen.update(kwargs)
        return _Response({
            "title": "Example page",
            "content": "abcdefghij",
        })

    monkeypatch.setattr(httpx, "post", post)
    backend = DeepSeekFetchBackend(
        api_key="secret",
        timeout=9,
        max_chars=6,
    )
    page = backend.fetch("https://example.com/page")

    assert seen["url"] == "https://api.deepseek.com/v1/tools/fetch"
    assert seen["headers"]["Authorization"] == "Bearer secret"
    assert seen["json"] == {"url": "https://example.com/page"}
    assert seen["timeout"] == 9
    assert page.title == "Example page"
    assert page.content == "abcdef"
    assert json.dumps(page.as_dict())


def test_fetch_strips_url_fragments_before_calling_the_api(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    seen: dict = {}

    def post(url, **kwargs):
        seen.update(kwargs["json"])
        return _Response({"title": "Page", "content": "body"})

    monkeypatch.setattr(httpx, "post", post)
    page = DeepSeekFetchBackend(api_key="secret").fetch(
        "https://example.com/page#section"
    )
    assert seen["url"] == "https://example.com/page"
    assert page.url == "https://example.com/page"

