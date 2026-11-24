"""Host-side DeepSeek Search and Fetch services for agent tools."""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urldefrag

from .errors import MissingAPIKey
from .tools import FetchedPage, SearchHit

DEFAULT_DEEPSEEK_RESEARCH_BASE_URL = "https://api.deepseek.com"


def _resolve_key(api_key: str) -> str:
    if api_key.strip():
        return api_key.strip()
    from .llm import resolve_deepseek_api_key

    key = resolve_deepseek_api_key()
    if not key:
        raise MissingAPIKey(
            "DeepSeek research requires DEEPSEEK_API_KEY or deepseek.local.json"
        )
    return key


@dataclass
class DeepSeekSearchBackend:
    """Standalone Search API with page content enabled by default."""

    api_key: str = field(default="", repr=False)
    base_url: str = DEFAULT_DEEPSEEK_RESEARCH_BASE_URL
    timeout: float = 30.0
    _cache: dict[tuple[str, int], list[SearchHit]] = field(
        default_factory=dict,
        init=False,
        repr=False,
    )

    def search(self, query: str, *, limit: int = 5) -> list[SearchHit]:
        import httpx

        clean_query = query.strip()
        if not clean_query:
            raise ValueError("search query must not be empty")
        clean_query = clean_query[:128].rstrip()
        count = max(1, min(int(limit), 20))
        cache_key = (clean_query.casefold(), count)
        if cache_key in self._cache:
            return list(self._cache[cache_key])
        response = httpx.post(
            self.base_url.rstrip("/") + "/v1/tools/search",
            headers={
                "Authorization": f"Bearer {_resolve_key(self.api_key)}",
                "Content-Type": "application/json",
            },
            json={
                "query": clean_query,
                "count": count,
                "need_content": True,
            },
            timeout=self.timeout,
        )
        response.raise_for_status()
        body = response.json()
        rows = body.get("results")
        if not isinstance(rows, list):
            raise ValueError("DeepSeek Search response is missing results")
        hits = [
            SearchHit(
                title=str(row.get("title", "")),
                url=str(row.get("url", "")),
                snippet=str(row.get("snippet", "")),
                summary=str(row.get("summary", "")),
                content=str(row.get("content", "")),
                date=str(row.get("date") or ""),
                site_name=str(row.get("site_name") or ""),
                authority=int(row.get("authority", -1)),
            )
            for row in rows
            if isinstance(row, dict)
        ]
        self._cache[cache_key] = list(hits)
        return hits


@dataclass
class DeepSeekFetchBackend:
    """Standalone Fetch API that converts a page to bounded Markdown."""

    api_key: str = field(default="", repr=False)
    base_url: str = DEFAULT_DEEPSEEK_RESEARCH_BASE_URL
    timeout: float = 30.0
    max_chars: int = 24_000
    _cache: dict[str, FetchedPage] = field(
        default_factory=dict,
        init=False,
        repr=False,
    )

    def fetch(self, url: str) -> FetchedPage:
        import httpx

        clean_url = urldefrag(url.strip())[0]
        if not clean_url:
            raise ValueError("fetch URL must not be empty")
        if clean_url in self._cache:
            return self._cache[clean_url]
        response = httpx.post(
            self.base_url.rstrip("/") + "/v1/tools/fetch",
            headers={
                "Authorization": f"Bearer {_resolve_key(self.api_key)}",
                "Content-Type": "application/json",
            },
            json={"url": clean_url},
            timeout=self.timeout,
        )
        response.raise_for_status()
        body = response.json()
        content = body.get("content")
        if not isinstance(content, str):
            raise ValueError("DeepSeek Fetch response is missing content")
        if self.max_chars > 0:
            content = content[: self.max_chars]
        page = FetchedPage(
            url=clean_url,
            title=str(body.get("title") or ""),
            content=content,
        )
        self._cache[clean_url] = page
        return page

