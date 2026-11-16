import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup, SoupStrainer

from football_kg.preprocessing.agent_parser import (
    parse_agent_mentions,
    parse_relation_person_mentions,
)


LOGGER = logging.getLogger(__name__)
DISCOVERY_INDEX_VERSION = 1


def read_discovery_index(path: str | Path) -> dict[str, Any]:
    path = Path(path)
    if not path.exists():
        return {"version": DISCOVERY_INDEX_VERSION, "pages": {}}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("version") != DISCOVERY_INDEX_VERSION:
        raise ValueError(f"unsupported discovery index version: {payload.get('version')}")
    if not isinstance(payload.get("pages"), dict):
        raise ValueError("discovery index pages must be an object")
    return payload


def write_discovery_index(path: str | Path, payload: dict[str, Any]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    temporary.replace(path)


EntryBuilder = Callable[[str, dict[str, object]], dict[str, object]]


def discovery_entry(
    requested_title: str,
    page: dict[str, object],
    soup: BeautifulSoup | None = None,
) -> dict[str, object]:
    """Extract the small discovery-only projection of one cached Wikipedia page."""
    html = str(page.get("html", ""))
    soup = soup or BeautifulSoup(html, "html.parser", parse_only=SoupStrainer("p"))
    agent_links = [
        {"title": row["title"], "url": row["url"]}
        for row in parse_agent_mentions(html, soup)
    ]
    relation_links = [
        {
            "title": row["title"],
            "url": row["url"],
            "role": row["role"],
            "relationship": row["relationship"],
        }
        for row in parse_relation_person_mentions(html, soup)
    ]
    return {
        "requested_title": requested_title,
        "canonical_title": str(page.get("title", requested_title)),
        "page_id": str(page.get("page_id", "")),
        "revision_id": str(page.get("revision_id", "")),
        "outbound_agent_links": agent_links,
        "outbound_relation_links": relation_links,
    }


def upsert_discovery_page(
    path: str | Path,
    requested_title: str,
    page: dict[str, object],
    entry_builder: EntryBuilder = discovery_entry,
) -> None:
    payload = read_discovery_index(path)
    payload["pages"][requested_title] = entry_builder(requested_title, page)
    write_discovery_index(path, payload)


def ensure_discovery_index(
    client: object,
    source_titles: list[str],
    path: str | Path,
    required_fields: tuple[str, ...] = (
        "outbound_agent_links",
        "outbound_relation_links",
    ),
    entry_builder: EntryBuilder = discovery_entry,
) -> tuple[dict[str, Any], int]:
    """Backfill only sources absent from the lightweight index, then return it."""
    payload = read_discovery_index(path)
    pages = payload["pages"]
    missing = [
        title
        for title in source_titles
        if title not in pages or any(field not in pages[title] for field in required_fields)
    ]
    indexed = 0
    for title in missing:
        try:
            page = client.fetch_page(title)  # type: ignore[attr-defined]
            pages[title] = entry_builder(title, page)
            indexed += 1
        except Exception as exc:
            LOGGER.debug("Could not backfill discovery index for %s: %s", title, exc)
    if indexed:
        write_discovery_index(path, payload)
    LOGGER.info(
        "Discovery index: %d hits, %d backfilled, %d unavailable",
        len(source_titles) - len(missing),
        indexed,
        len(missing) - indexed,
    )
    return payload, indexed
