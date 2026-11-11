import logging
import os
import random
import time
from datetime import datetime, timezone
from collections.abc import Mapping
from typing import Any

import httpx

from football_kg.ingestion.cache import JsonCache

LOGGER = logging.getLogger(__name__)


class MediaWikiError(RuntimeError):
    pass


def normalize_properties(value: object) -> dict[str, Any]:
    """Normalize MediaWiki parse properties across format-version response shapes."""
    if isinstance(value, Mapping):
        normalized: dict[str, Any] = {}
        for name, item in value.items():
            if isinstance(item, Mapping):
                normalized[str(name)] = item.get("*", item.get("value"))
            else:
                normalized[str(name)] = item
        return normalized
    if isinstance(value, list):
        normalized = {}
        for item in value:
            if not isinstance(item, Mapping) or not item.get("name"):
                continue
            normalized[str(item["name"])] = item.get("*", item.get("value"))
        return normalized
    return {}


class MediaWikiClient:
    """Small serial MediaWiki Action API client with retry, revision cache and etiquette."""

    def __init__(
        self,
        api_url: str = "https://en.wikipedia.org/w/api.php",
        user_agent: str | None = None,
        timeout_seconds: float = 30,
        retries: int = 5,
        min_delay_seconds: float = 1.0,
        maxlag_seconds: int = 5,
        cache: JsonCache | None = None,
    ) -> None:
        self.api_url = api_url
        self.user_agent = user_agent or os.getenv("WIKI_USER_AGENT", "")
        if not self.user_agent or "YOUR_CONTACT" in self.user_agent:
            raise ValueError(
                "Set WIKI_USER_AGENT to an application name and real contact before live crawling"
            )
        self.timeout_seconds = timeout_seconds
        self.retries = retries
        self.min_delay_seconds = min_delay_seconds
        self.maxlag_seconds = maxlag_seconds
        self.cache = cache or JsonCache()
        self._last_request = 0.0
        self._client = httpx.Client(
            timeout=timeout_seconds,
            headers={"User-Agent": self.user_agent, "Accept": "application/json"},
            follow_redirects=True,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "MediaWikiClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _wait(self) -> None:
        elapsed = time.monotonic() - self._last_request
        if elapsed < self.min_delay_seconds:
            time.sleep(self.min_delay_seconds - elapsed)

    def _request(self, params: dict[str, Any]) -> dict[str, Any]:
        params = {"format": "json", "formatversion": 2, "maxlag": self.maxlag_seconds, **params}
        error: Exception | None = None
        for attempt in range(self.retries + 1):
            self._wait()
            try:
                response = self._client.get(self.api_url, params=params)
                self._last_request = time.monotonic()
                if response.status_code in {429, 502, 503, 504}:
                    raise MediaWikiError(f"transient HTTP {response.status_code}")
                response.raise_for_status()
                payload = response.json()
                if "error" in payload:
                    code = payload["error"].get("code", "api-error")
                    if code == "maxlag":
                        raise MediaWikiError(f"MediaWiki maxlag: {payload['error']}")
                    raise MediaWikiError(str(payload["error"]))
                return payload
            except (httpx.HTTPError, ValueError, MediaWikiError) as exc:
                error = exc
                if attempt >= self.retries:
                    break
                delay = min(30.0, (2**attempt) + random.random())
                LOGGER.warning("MediaWiki request failed; retrying in %.1fs: %s", delay, exc)
                time.sleep(delay)
        raise MediaWikiError(f"MediaWiki request failed after retries: {error}")

    def fetch_page(self, title: str, force_refresh: bool = False) -> dict[str, Any]:
        cached = None if force_refresh else self.cache.get("titles", title)
        if cached and cached.get("revision_id"):
            cached["cache_hit"] = True
            return cached
        metadata_payload = self._request(
            {
                "action": "query",
                "titles": title,
                "redirects": 1,
                "prop": "info|pageprops|revisions",
                "inprop": "url",
                "rvprop": "ids",
                "rvlimit": 1,
            }
        )
        pages = metadata_payload.get("query", {}).get("pages", [])
        if not pages or pages[0].get("missing") is True:
            raise MediaWikiError(f"page not returned: {title}")
        metadata = pages[0]
        revisions = metadata.get("revisions", [])
        revision_id = str(revisions[0].get("revid", "")) if revisions else ""
        if not revision_id:
            raise MediaWikiError(f"revision ID not returned: {title}")
        payload = self._request(
            {
                "action": "parse",
                "page": metadata.get("title", title),
                "redirects": 1,
                "prop": "text|wikitext|sections|links|properties",
                "disabletoc": 1,
            }
        )
        parsed = payload.get("parse")
        if not parsed:
            raise MediaWikiError(f"page not returned: {title}")
        properties = normalize_properties(parsed.get("properties", {}))
        page_properties = normalize_properties(metadata.get("pageprops", {}))
        page = {
            "title": parsed["title"],
            "page_id": str(parsed["pageid"]),
            "revision_id": revision_id,
            "wikidata_id": page_properties.get("wikibase_item")
            or properties.get("wikibase_item"),
            "url": metadata.get("fullurl")
            or "https://en.wikipedia.org/wiki/" + parsed["title"].replace(" ", "_"),
            "html": parsed.get("text", ""),
            "wikitext": parsed.get("wikitext", ""),
            "sections": parsed.get("sections", []),
            "links": parsed.get("links", []),
            "retrieved_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "source_type": "wikipedia",
            "source_license": "CC BY-SA 4.0",
            "cache_hit": False,
        }
        revision_key = f"{page['page_id']}:{page['revision_id']}"
        self.cache.put("revisions", revision_key, page)
        self.cache.put("titles", title, page)
        return page

    def search_titles(self, query: str, limit: int = 20) -> list[str]:
        """Return main-namespace Wikipedia titles for a relation discovery query.

        Search results are cached separately from article revisions.  The query is
        intentionally generic: callers decide which relation-oriented queries to
        run, while the MediaWiki API decides which pages belong in the frontier.
        """
        cache_key = f"{limit}:{query}"
        cached = self.cache.get("searches", cache_key)
        if cached is not None:
            return [str(title) for title in cached.get("titles", [])]
        payload = self._request(
            {
                "action": "query",
                "list": "search",
                "srsearch": query,
                "srnamespace": 0,
                "srlimit": min(max(limit, 1), 50),
                "srprop": "",
            }
        )
        titles = [
            str(row["title"])
            for row in payload.get("query", {}).get("search", [])
            if row.get("title")
        ]
        self.cache.put("searches", cache_key, {"query": query, "titles": titles})
        return titles
