import json
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

from bs4 import BeautifulSoup

from football_kg.ingestion.seed_discovery import discover_club_people_candidates
from football_kg.preprocessing.agent_parser import (
    parse_agent_mentions,
    parse_relation_person_mentions,
)
from football_kg.preprocessing.infobox_parser import (
    infer_entity_type,
    infer_person_roles,
    parse_career_tables,
    parse_infobox_profile,
)
from football_kg.preprocessing.roster_parser import parse_squad_tables, season_page_context
from football_kg.preprocessing.wiki_parser import extract_anchors, parse_sections


PREPROCESS_VERSION = 3
_PREPROCESS_VERSION_FIELD = "_preprocess_version"


def _cache_identity(page: dict[str, object]) -> tuple[str, str] | None:
    page_id = page.get("page_id")
    revision_id = page.get("revision_id")
    if page_id is None or revision_id is None:
        return None
    return str(page_id), str(revision_id)


def _preprocess_cache_index(path: Path) -> dict[tuple[str, str], int]:
    """Index valid cached pages by byte offset without retaining their contents."""
    offsets: dict[tuple[str, str], int] = {}
    if not path.exists():
        return offsets
    with path.open("rb") as handle:
        while True:
            offset = handle.tell()
            line = handle.readline()
            if not line:
                break
            if not line.strip():
                continue
            page = json.loads(line)
            identity = _cache_identity(page)
            version = page.get(_PREPROCESS_VERSION_FIELD)
            is_current = version == PREPROCESS_VERSION
            is_legacy_current = version is None and PREPROCESS_VERSION == 1
            if identity is not None and (is_current or is_legacy_current):
                offsets[identity] = offset
    return offsets


def _read_cached_page(handle: BinaryIO, offset: int) -> dict[str, object]:
    handle.seek(offset)
    line = handle.readline()
    if not line:
        raise ValueError(f"missing preprocess cache line at byte offset {offset}")
    return json.loads(line)


def preprocess_page(page: dict[str, object]) -> dict[str, object]:
    """Normalize one fetched Wikipedia page without touching pipeline snapshots."""
    html = str(page.get("html", ""))
    soup = BeautifulSoup(html, "html.parser")
    career = parse_career_tables(html, soup)
    entity_type_hint = infer_entity_type(html, career, soup)
    person_roles = infer_person_roles(html, career, soup)
    if entity_type_hint is None and person_roles:
        entity_type_hint = "Person"
    season_context = season_page_context(str(page.get("title") or ""))
    if season_context is not None:
        # A club-season article contains squad data, but is not a club entity.
        entity_type_hint = None
        person_roles = []
    anchors = extract_anchors(html, soup)
    agent_mentions = parse_agent_mentions(html, soup)
    relation_people = parse_relation_person_mentions(html, soup)
    club_people = (
        discover_club_people_candidates(page, soup)
        if entity_type_hint == "Club"
        else []
    )
    roster_records = (
        parse_squad_tables(
            html,
            season_context[0],
            str(page.get("url") or ""),
        )
        if season_context
        else []
    )
    if season_context:
        for record in roster_records:
            record["club_title"] = season_context[1]
    sections = parse_sections(html, soup)
    return {
        "title": page.get("title"),
        "page_id": page.get("page_id"),
        "revision_id": page.get("revision_id"),
        "wikidata_id": page.get("wikidata_id"),
        "url": page.get("url"),
        "retrieved_at": page.get("retrieved_at"),
        "source_type": page.get("source_type", "wikipedia"),
        "source_license": page.get("source_license"),
        "entity_type_hint": entity_type_hint,
        "person_roles": person_roles,
        "sections": [section.__dict__ for section in sections],
        "anchors": anchors,
        "career": career,
        "profile": parse_infobox_profile(soup, entity_type_hint),
        "club_people": club_people,
        "agent_mentions": agent_mentions,
        "relation_people": relation_people,
        "roster_records": roster_records,
    }


def preprocess_raw(input_dir: str | Path, output_path: str | Path) -> dict[str, int]:
    input_dir = Path(input_dir)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cache_index = _preprocess_cache_index(output_path)
    cache_hits = 0
    cache_misses = 0
    pages_written = 0
    checkpoint_path = input_dir / "checkpoint.json"
    active_files: set[str] | None = None
    if checkpoint_path.exists():
        checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if "files" in checkpoint:
            active_files = set(checkpoint["files"])
    paths = (
        [input_dir / name for name in sorted(active_files)]
        if active_files is not None
        else [path for path in sorted(input_dir.glob("*.json")) if path.name != "checkpoint.json"]
    )
    temporary = output_path.with_suffix(output_path.suffix + ".tmp")
    cache_handle = output_path.open("rb") if output_path.exists() else None
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            for path in paths:
                if not path.is_file():
                    continue
                page = json.loads(path.read_text(encoding="utf-8"))
                offset = cache_index.get(_cache_identity(page))
                if offset is not None and cache_handle is not None:
                    processed = dict(_read_cached_page(cache_handle, offset))
                    cache_hits += 1
                else:
                    processed = preprocess_page(page)
                    cache_misses += 1
                processed[_PREPROCESS_VERSION_FIELD] = PREPROCESS_VERSION
                handle.write(json.dumps(processed, ensure_ascii=False) + "\n")
                pages_written += 1
    finally:
        if cache_handle is not None:
            cache_handle.close()
    temporary.replace(output_path)
    return {
        "input_files": pages_written,
        "pages_written": pages_written,
        "cache_hits": cache_hits,
        "cache_misses": cache_misses,
    }


def iter_preprocessed(path: str | Path) -> Iterator[dict[str, object]]:
    path = Path(path)
    if not path.exists():
        return
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def read_preprocessed(path: str | Path) -> list[dict[str, object]]:
    return list(iter_preprocessed(path))
