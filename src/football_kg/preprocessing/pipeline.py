import json
from pathlib import Path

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
)
from football_kg.preprocessing.roster_parser import parse_squad_tables, season_page_context
from football_kg.preprocessing.wiki_parser import extract_anchors, parse_sections


def preprocess_raw(input_dir: str | Path, output_path: str | Path) -> dict[str, int]:
    input_dir = Path(input_dir)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    pages = []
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
    for path in paths:
        if not path.is_file():
            continue
        page = json.loads(path.read_text(encoding="utf-8"))
        html = page.get("html", "")
        soup = BeautifulSoup(html, "html.parser")
        career = parse_career_tables(html, soup)
        entity_type_hint = infer_entity_type(html, career, soup)
        person_roles = infer_person_roles(html, career, soup)
        if entity_type_hint is None and person_roles:
            entity_type_hint = "Person"
        anchors = extract_anchors(html, soup)
        agent_mentions = parse_agent_mentions(html, soup)
        relation_people = parse_relation_person_mentions(html, soup)
        club_people = (
            discover_club_people_candidates(page, soup)
            if entity_type_hint == "Club"
            else []
        )
        season_context = season_page_context(str(page.get("title") or ""))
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
        pages.append(
            {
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
                "club_people": club_people,
                "agent_mentions": agent_mentions,
                "relation_people": relation_people,
                "roster_records": roster_records,
            }
        )
    with output_path.open("w", encoding="utf-8") as handle:
        for page in pages:
            handle.write(json.dumps(page, ensure_ascii=False) + "\n")
    return {"input_files": len(pages), "pages_written": len(pages)}


def read_preprocessed(path: str | Path) -> list[dict[str, object]]:
    path = Path(path)
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]
