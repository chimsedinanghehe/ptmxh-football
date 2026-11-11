"""Inspect one Wikipedia article without changing production snapshots."""

from __future__ import annotations

from collections import Counter
from typing import Any
from urllib.parse import unquote, urlparse

from football_kg.config import load_settings
from football_kg.extraction.structured_relations import extract_structured_pages
from football_kg.ingestion.mediawiki_client import MediaWikiClient
from football_kg.ingestion.seed_discovery import discover_club_candidates
from football_kg.preprocessing.pipeline import preprocess_page


def wikipedia_title_from_url(value: str) -> str:
    """Return an English Wikipedia main-namespace title from a safe article URL."""
    raw = value.strip()
    if not raw:
        raise ValueError("Hãy nhập URL bài viết Wikipedia")
    parsed = urlparse(raw)
    if parsed.scheme != "https" or (parsed.hostname or "").casefold() != "en.wikipedia.org":
        raise ValueError("Chỉ chấp nhận URL https://en.wikipedia.org/wiki/...")
    if not parsed.path.startswith("/wiki/"):
        raise ValueError("URL phải trỏ trực tiếp tới một bài viết /wiki/...")
    title = unquote(parsed.path.removeprefix("/wiki/")).replace("_", " ").strip()
    if not title or ":" in title:
        raise ValueError("Chỉ chấp nhận bài viết thuộc main namespace của Wikipedia")
    return title


def _candidate(
    row: dict[str, Any],
    *,
    source: str,
    rule: str,
    reason: str,
) -> dict[str, Any]:
    return {
        "title": str(row.get("title") or row.get("name") or ""),
        "url": row.get("url"),
        "role": row.get("role") or row.get("entity_type") or "unknown",
        "relationship": row.get("relationship"),
        "source": source,
        "rule": rule,
        "reason": reason,
        "sentence": row.get("sentence"),
        "status": row.get("status", "candidate"),
    }


def _discovery_rows(raw_page: dict[str, Any], page: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in discover_club_candidates(raw_page):
        rows.append(
            _candidate(
                item,
                source="league_table",
                rule="season_team_column_v1",
                reason="Liên kết nằm trong cột Team/Club của bảng mùa giải.",
            )
        )
    for item in page.get("club_people", []):
        role = str(item.get("role") or "person")
        rows.append(
            _candidate(
                item,
                source="club_page",
                rule=f"club_current_{role}_v1",
                reason=(
                    "Liên kết nằm trong Infobox huấn luyện viên hiện tại."
                    if role == "coach"
                    else "Liên kết nằm trong bảng đội hình hiện tại."
                ),
            )
        )
    for item in page.get("agent_mentions", []):
        rows.append(
            _candidate(
                item,
                source="biography",
                rule="explicit_agent_link_v1",
                reason="Tên được liên kết trong ngữ cảnh agent hoặc representation.",
            )
        )
    for item in page.get("relation_people", []):
        rows.append(
            _candidate(
                item,
                source="relation_context",
                rule=f"linked_{item.get('relationship', 'person')}_target_v1",
                reason="Tên được liên kết đúng vị trí đối tượng của một quan hệ đặc biệt.",
            )
        )

    unique: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in rows:
        key = (row["title"].casefold(), str(row["role"]), str(row["rule"]))
        unique.setdefault(key, row)
    return list(unique.values())


def inspect_fetched_page(raw_page: dict[str, Any]) -> dict[str, Any]:
    """Explain each output produced from one already-fetched MediaWiki page."""
    page = preprocess_page(raw_page)
    entities, evidence, relations = extract_structured_pages([page])
    discoveries = _discovery_rows(raw_page, page)
    sections = list(page.get("sections", []))
    career = dict(page.get("career", {}))
    senior_career = list(career.get("senior_career", []))
    managerial_career = list(career.get("managerial_career", []))
    paragraphs = [
        paragraph
        for section in sections
        for paragraph in section.get("paragraphs", [])
    ]
    roles = list(page.get("person_roles", []))
    entity_types = Counter(str(entity.entity_type) for entity in entities)
    relation_types = Counter(str(relation.relation_type) for relation in relations)
    return {
        "phase": {
            "number": 1,
            "name": "Ingestion / Discovery",
            "description": "Đọc một bài nguồn và tìm các trang liên quan có thể đưa vào frontier.",
            "preview_phase": "Phase 2 preprocessing được hiển thị để giải thích parser.",
        },
        "article": {
            "title": raw_page.get("title"),
            "url": raw_page.get("url"),
            "page_id": raw_page.get("page_id"),
            "revision_id": raw_page.get("revision_id"),
            "wikidata_id": raw_page.get("wikidata_id"),
            "retrieved_at": raw_page.get("retrieved_at"),
            "cache_hit": bool(raw_page.get("cache_hit")),
            "source_license": raw_page.get("source_license"),
        },
        "classification": {
            "entity_type": page.get("entity_type_hint") or "Unknown",
            "roles": roles,
            "explanation": (
                "Phân loại từ Infobox, bảng sự nghiệp và mô tả đầu bài."
                if page.get("entity_type_hint")
                else "Parser chưa tìm thấy tín hiệu Person hoặc Club đủ mạnh."
            ),
        },
        "counts": {
            "sections": len(sections),
            "paragraphs": len(paragraphs),
            "anchors": len(page.get("anchors", [])),
            "discoveries": len(discoveries),
            "career_rows": len(senior_career) + len(managerial_career),
            "roster_rows": len(page.get("roster_records", [])),
            "preview_entities": len(entities),
            "preview_relations": len(relations),
        },
        "sections": [
            {
                "heading": section.get("heading"),
                "paragraph_count": len(section.get("paragraphs", [])),
                "preview": str((section.get("paragraphs") or [""])[0])[:280],
            }
            for section in sections[:40]
        ],
        "discoveries": discoveries,
        "structured_facts": {
            "senior_career": senior_career,
            "managerial_career": managerial_career,
            "roster_records": list(page.get("roster_records", [])),
        },
        "graph_preview": {
            "entities": [entity.model_dump(mode="json") for entity in entities],
            "relations": [relation.model_dump(mode="json") for relation in relations],
            "evidence_count": len(evidence),
            "entity_types": dict(sorted(entity_types.items())),
            "relation_types": dict(sorted(relation_types.items())),
            "note": (
                "Đây chỉ là preview từ một bài. Các relation cần endpoint chưa được xác minh "
                "có thể chưa tạo thành cạnh cho đến khi trang liên quan được crawl."
            ),
        },
    }


def inspect_wikipedia_article(url: str, *, force_refresh: bool = False) -> dict[str, Any]:
    """Fetch and inspect exactly one English Wikipedia article."""
    title = wikipedia_title_from_url(url)
    settings = load_settings()
    with MediaWikiClient(
        api_url=settings.crawl.api_url,
        timeout_seconds=settings.crawl.timeout_seconds,
        retries=settings.crawl.retries,
        min_delay_seconds=settings.crawl.min_delay_seconds,
        maxlag_seconds=settings.crawl.maxlag_seconds,
    ) as client:
        raw_page = client.fetch_page(title, force_refresh=force_refresh)
    return inspect_fetched_page(raw_page)
