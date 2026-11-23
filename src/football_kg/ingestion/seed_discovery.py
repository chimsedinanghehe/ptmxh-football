import logging
from collections.abc import Iterable
import inspect
import math
from pathlib import Path
import re
from urllib.parse import quote

from bs4 import BeautifulSoup

from football_kg.config import load_yaml
from football_kg.ingestion.discovery_index import discovery_entry, ensure_discovery_index
from football_kg.ingestion.mediawiki_client import MediaWikiClient
from football_kg.models.entity import Entity
from football_kg.models.relation import Relation
from football_kg.preprocessing.agent_parser import (
    parse_agent_mentions,
    parse_relation_person_mentions,
)

LOGGER = logging.getLogger(__name__)
_LEAGUE_SEASON = re.compile(r"^(\d{4}[–—-]\d{2})\s+Premier League$", re.IGNORECASE)

SUPPORTED_PRIORITY_RELATIONS = (
    "TACTICALLY_INFLUENCED_BY",
    "CONFLICTED_WITH",
)
RELATION_DISCOVERY_KINDS = {
    "TACTICALLY_INFLUENCED_BY": "tactical",
    "CONFLICTED_WITH": "conflict",
}
DISCOVERY_KIND_RELATIONS = {kind: relation for relation, kind in RELATION_DISCOVERY_KINDS.items()}


def normalize_priority_relations(relations: Iterable[str] | None) -> tuple[str, ...]:
    """Validate and de-duplicate relation families supported by targeted crawl."""
    if relations is None:
        return ()
    normalized: list[str] = []
    for value in relations:
        relation = str(value).strip().upper()
        if relation not in SUPPORTED_PRIORITY_RELATIONS:
            supported = ", ".join(SUPPORTED_PRIORITY_RELATIONS)
            raise ValueError(f"unsupported priority relation {value!r}; choose from: {supported}")
        if relation not in normalized:
            normalized.append(relation)
    return tuple(normalized)


def discover_candidate_relation_endpoints(
    entities: Iterable[Entity],
    relations: Iterable[Relation],
    relation_types: Iterable[str],
    exclude_titles: set[str] | None = None,
) -> list[dict[str, str]]:
    """Prioritize unresolved endpoints that can promote existing relation candidates."""
    selected = normalize_priority_relations(relation_types)
    selected_set = set(selected)
    excluded = {title.casefold() for title in (exclude_titles or set())}
    entity_by_id = {entity.entity_id: entity for entity in entities}
    rows_by_relation: dict[str, list[dict[str, str]]] = {relation: [] for relation in selected}
    seen_by_relation = {relation: set(excluded) for relation in selected}
    for relation in relations:
        relation_type = str(relation.relation_type)
        if relation_type not in selected_set or relation.verification_status != "candidate":
            continue
        for entity_id in (relation.source_id, relation.target_id):
            entity = entity_by_id.get(entity_id)
            if entity is None or entity.verification_status == "accepted":
                continue
            title = (entity.canonical_title or entity.name).strip()
            key = title.casefold()
            if not title or key in seen_by_relation[relation_type]:
                continue
            seen_by_relation[relation_type].add(key)
            rows_by_relation[relation_type].append(
                {
                    "title": title,
                    "url": entity.wikipedia_url or "",
                    "discovered_from": "candidate-relation-endpoint",
                    "entity_type": "Person",
                    "role": "person",
                    "relation_type": relation_type,
                    "status": "candidate",
                }
            )

    result: list[dict[str, str]] = []
    global_seen = set(excluded)
    for index in range(max((len(rows) for rows in rows_by_relation.values()), default=0)):
        for relation_type in selected:
            rows = rows_by_relation[relation_type]
            if index >= len(rows):
                continue
            row = rows[index]
            key = row["title"].casefold()
            if key in global_seen:
                continue
            global_seen.add(key)
            result.append(row)
    return result


def configured_titles(path: str | Path, group: str = "live_smoke") -> list[str]:
    config = load_yaml(path)
    rows = config.get(group, [])
    return [row["title"] for row in rows if isinstance(row, dict) and row.get("title")]


def merge_discovered_titles(
    configured: list[str], candidates: list[dict[str, str]], limit: int | None = None
) -> list[str]:
    """Merge configured and discovered titles, preserving order and removing duplicates."""
    titles: list[str] = []
    seen: set[str] = set()
    for title in [*configured, *(row.get("title", "") for row in candidates)]:
        normalized = title.strip()
        key = normalized.casefold()
        if not normalized or key in seen:
            continue
        seen.add(key)
        titles.append(normalized)
        if limit and len(titles) >= limit:
            break
    return titles


def discover_club_candidates(
    page: dict[str, object], soup: BeautifulSoup | None = None
) -> list[dict[str, str]]:
    """Find club links inside tables headed Teams/Clubs; output remains reviewable candidates."""
    soup = soup or BeautifulSoup(str(page.get("html", "")), "html.parser")
    candidates: dict[str, dict[str, str]] = {}
    for table in soup.select("table"):
        context = " ".join(
            node.get_text(" ", strip=True)
            for node in [table.find_previous(["h2", "h3"]), table.find("caption")]
            if node
        ).lower()
        if not any(cue in context for cue in ("stadium", "location", "league table")):
            continue
        team_column: int | None = None
        for row in table.select("tr"):
            cells = row.find_all(["th", "td"], recursive=False)
            for index, cell in enumerate(cells):
                if cell.name != "th":
                    continue
                heading = cell.get_text(" ", strip=True).lower()
                if heading in {"team", "teams", "club", "clubs"}:
                    team_column = index
                    break
            if team_column is not None:
                break
        if team_column is None:
            continue
        for row in table.select("tr"):
            cells = row.find_all(["th", "td"], recursive=False)
            if len(cells) <= team_column:
                continue
            anchor = cells[team_column].select_one("a[href^='./'], a[href^='/wiki/']")
            if anchor is None:
                continue
            title = anchor.get("title") or anchor.get_text(" ", strip=True)
            if not title or any(mark in title for mark in ("Premier League", "season", "List of")):
                continue
            candidates[title] = {
                "title": title,
                "url": "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_")),
                "discovered_from": str(page.get("url", "")),
                "entity_type": "Club",
                "role": "club",
                "status": "candidate",
            }
    return sorted(candidates.values(), key=lambda item: item["title"])


def discover_from_seasons(
    client: MediaWikiClient,
    seed_path: str | Path = "config/seeds.yaml",
    limit: int | None = None,
    target_candidates: int | None = None,
    exclude_titles: set[str] | None = None,
    discovery_index_path: str | Path | None = None,
) -> list[dict[str, str]]:
    titles = configured_titles(seed_path, "seasons")
    if limit:
        titles = titles[:limit]
    excluded = {title.casefold() for title in (exclude_titles or set())}
    result: dict[str, dict[str, str]] = {}
    indexed_pages: dict[str, dict[str, object]] | None = None
    if discovery_index_path is not None:
        index, _ = ensure_discovery_index(
            client,
            titles,
            discovery_index_path,
            required_fields=("outbound_club_links",),
            entry_builder=frontier_discovery_entry,
        )
        indexed_pages = index["pages"]
    for title in titles:
        candidates = (
            indexed_pages.get(title, {}).get("outbound_club_links", [])
            if indexed_pages is not None
            else discover_club_candidates(client.fetch_page(title))
        )
        for candidate in candidates:
            if candidate["title"].casefold() in excluded:
                continue
            result[candidate["title"]] = candidate
        if target_candidates and len(result) >= target_candidates:
            break
    return sorted(result.values(), key=lambda item: item["title"])


def discover_club_season_pages(
    client: MediaWikiClient,
    seed_path: str | Path = "config/seeds.yaml",
    discovery_index_path: str | Path | None = None,
) -> list[dict[str, str]]:
    """Construct verifiable Wikipedia club-season article candidates round-robin."""
    per_season: list[list[dict[str, str]]] = []
    season_titles = configured_titles(seed_path, "seasons")
    indexed_pages: dict[str, dict[str, object]] | None = None
    if discovery_index_path is not None:
        index, _ = ensure_discovery_index(
            client,
            season_titles,
            discovery_index_path,
            required_fields=("outbound_club_links",),
            entry_builder=frontier_discovery_entry,
        )
        indexed_pages = index["pages"]
    for season_title in season_titles:
        match = _LEAGUE_SEASON.match(season_title)
        if match is None:
            continue
        rows: list[dict[str, str]] = []
        clubs = (
            indexed_pages.get(season_title, {}).get("outbound_club_links", [])
            if indexed_pages is not None
            else discover_club_candidates(client.fetch_page(season_title))
        )
        for club in clubs:
            title = f"{match.group(1)} {club['title']} season"
            rows.append(
                {
                    "title": title,
                    "url": "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_")),
                    "discovered_from": str(club.get("discovered_from", "")),
                    "entity_type": "RosterSource",
                    "role": "roster_source",
                    "status": "candidate",
                }
            )
        if rows:
            per_season.append(rows)

    # Interleave seasons so a bounded crawl does not exhaust its budget on one year.
    result: list[dict[str, str]] = []
    for index in range(max((len(rows) for rows in per_season), default=0)):
        for rows in per_season:
            if index < len(rows):
                result.append(rows[index])
    return result


def discover_club_people_candidates(
    page: dict[str, object], soup: BeautifulSoup | None = None
) -> list[dict[str, str]]:
    """Find the current manager/head coach and current-squad players on a club page."""
    soup = soup or BeautifulSoup(str(page.get("html", "")), "html.parser")
    candidates: dict[str, dict[str, str]] = {}

    def add(anchor: object, role: str) -> None:
        title = anchor.get("title") or anchor.get_text(" ", strip=True)  # type: ignore[attr-defined]
        title = str(title).strip()
        if not title or ":" in title or title.casefold().startswith("list of "):
            return
        key = title.casefold()
        candidates.setdefault(
            key,
            {
                "title": title,
                "url": "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_")),
                "discovered_from": str(page.get("url", "")),
                "entity_type": "Person",
                "role": role,
                "status": "candidate",
            },
        )

    manager_headings = {"manager", "head coach", "head coach(es)", "coach"}
    for row in soup.select("table.infobox tr"):
        heading = row.find("th", recursive=False)
        if heading is None or heading.get_text(" ", strip=True).casefold() not in manager_headings:
            continue
        value = row.find("td", recursive=False)
        anchor = value.select_one("a[href^='./'], a[href^='/wiki/']") if value else None
        if anchor is not None:
            add(anchor, "coach")

    # The football-squad class excludes board, staff and historical-manager tables that
    # can also contain generic Name/Player columns on long club pages.
    for table in soup.select("table.football-squad"):
        player_column: int | None = None
        for row in table.select("tr"):
            cells = row.find_all(["th", "td"], recursive=False)
            for index, cell in enumerate(cells):
                if cell.name == "th" and cell.get_text(" ", strip=True).casefold() == "player":
                    player_column = index
                    break
            if player_column is not None:
                break
        if player_column is None:
            continue
        for row in table.select("tr"):
            cells = row.find_all(["th", "td"], recursive=False)
            if len(cells) <= player_column:
                continue
            anchor = cells[player_column].select_one("a[href^='./'], a[href^='/wiki/']")
            if anchor is not None:
                add(anchor, "player")

    # Keep the manager first, then the squad order shown by the club page.
    return list(candidates.values())


def discover_people_from_clubs(
    client: MediaWikiClient,
    club_titles: list[str],
    target_candidates: int | None = None,
    exclude_titles: set[str] | None = None,
    discovery_index_path: str | Path | None = None,
) -> list[dict[str, str]]:
    """Discover people round-robin across clubs so one squad cannot consume the limit."""
    per_club: list[list[dict[str, str]]] = []
    indexed_pages: dict[str, dict[str, object]] | None = None
    if discovery_index_path is not None:
        index, _ = ensure_discovery_index(
            client,
            club_titles,
            discovery_index_path,
            required_fields=("outbound_people_links",),
            entry_builder=frontier_discovery_entry,
        )
        indexed_pages = index["pages"]
    for title in club_titles:
        try:
            candidates = (
                indexed_pages.get(title, {}).get("outbound_people_links", [])
                if indexed_pages is not None
                else discover_club_people_candidates(client.fetch_page(title))
            )
        except Exception as exc:  # one unavailable club must not stop seed discovery
            LOGGER.warning("Could not discover people from %s: %s", title, exc)
            continue
        if candidates:
            per_club.append(candidates)

    result: list[dict[str, str]] = []
    seen = {title.casefold() for title in (exclude_titles or set())}
    index = 0
    while per_club:
        next_round: list[list[dict[str, str]]] = []
        for candidates in per_club:
            if index < len(candidates):
                candidate = candidates[index]
                key = candidate["title"].casefold()
                if key not in seen:
                    seen.add(key)
                    result.append(candidate)
                    if target_candidates and len(result) >= target_candidates:
                        return result
            if index + 1 < len(candidates):
                next_round.append(candidates)
        per_club = next_round
        index += 1
    return result


def frontier_discovery_entry(
    requested_title: str,
    page: dict[str, object],
) -> dict[str, object]:
    """Build every lightweight outbound list needed by crawl-frontier discovery."""
    html = str(page.get("html", ""))
    soup = BeautifulSoup(html, "html.parser")
    entry = discovery_entry(requested_title, page, soup)
    entry["outbound_club_links"] = discover_club_candidates(page, soup)
    entry["outbound_people_links"] = discover_club_people_candidates(page, soup)
    return entry


def discover_agents_from_pages(
    client: MediaWikiClient,
    source_titles: list[str],
    target_candidates: int | None = None,
    exclude_titles: set[str] | None = None,
) -> list[dict[str, str]]:
    """Discover explicitly linked agents from already crawled biography pages."""
    agents, _ = discover_targeted_people_from_pages(
        client,
        source_titles,
        agent_target=target_candidates,
        relation_target=0,
        exclude_titles=exclude_titles,
    )
    return agents


def _expanded_relation_searches(config: dict[str, object]) -> list[dict[str, object]]:
    """Expand ``{club}`` query templates while preserving configured order."""
    raw_contexts = config.get("relation_search_contexts", [])
    contexts = [
        str(item.get("title") if isinstance(item, dict) else item).strip() for item in raw_contexts
    ]
    contexts = [context for context in contexts if context]
    expanded: list[dict[str, object]] = []
    seen: set[tuple[str, str]] = set()
    for raw_row in config.get("relation_searches", []):
        if not isinstance(raw_row, dict) or not raw_row.get("query"):
            continue
        template = str(raw_row["query"])
        row_contexts = contexts if "{club}" in template else [""]
        for context in row_contexts:
            query = template.replace("{club}", context).strip()
            relation = str(raw_row.get("relation_type", "")).strip().upper()
            key = (relation, query.casefold())
            if not query or key in seen:
                continue
            seen.add(key)
            expanded.append({**raw_row, "query": query})
    return expanded


def _search_supports_offset(search: object) -> bool:
    """Keep simple test/offline clients compatible with the paginated client."""
    try:
        parameters = inspect.signature(search).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(
        parameter.name == "offset" or parameter.kind == inspect.Parameter.VAR_KEYWORD
        for parameter in parameters
    )


def discover_relation_search_candidates(
    client: MediaWikiClient,
    seed_path: str | Path = "config/seeds.yaml",
    target_candidates: int | None = None,
    exclude_titles: set[str] | None = None,
    relation_types: Iterable[str] | None = None,
    require_relation_signal: bool = False,
    pre_screen_stats: dict[str, int] | None = None,
) -> list[dict[str, str]]:
    """Discover relation-rich pages from generic Wikipedia search queries.

    This deliberately stores queries, not hand-picked article titles. Results are
    interleaved so one abundant relation cannot consume the entire crawl batch.
    """
    search = getattr(client, "search_titles", None)
    if not callable(search):
        return []
    config = load_yaml(seed_path)
    queries = _expanded_relation_searches(config)
    selected_relations = (
        set(normalize_priority_relations(relation_types)) if relation_types is not None else None
    )
    if selected_relations is not None:
        queries = [
            row
            for row in queries
            if str(row.get("relation_type", "")).strip().upper() in selected_relations
        ]
    excluded = {title.casefold() for title in (exclude_titles or set())}
    settings = config.get("relation_search_settings", {})
    if not isinstance(settings, dict):
        settings = {}
    page_size = min(50, max(1, int(settings.get("page_size", 25))))
    max_pages = max(1, int(settings.get("max_pages_per_query", 8)))
    minimum_per_query = max(1, int(settings.get("minimum_candidates_per_query", 4)))
    oversample = max(1, int(settings.get("oversample_factor", 2)))
    per_query_goal = minimum_per_query
    if target_candidates and queries:
        per_query_goal = max(
            minimum_per_query,
            math.ceil(target_candidates / len(queries)) * oversample,
        )
    if pre_screen_stats is not None:
        pre_screen_stats.update({"checked": 0, "accepted": 0, "rejected": 0, "unavailable": 0})
    per_query: list[list[dict[str, str]]] = []
    for row in queries:
        query = str(row["query"])
        relation_type = str(row.get("relation_type", "")).strip().upper()
        screen_candidates = require_relation_signal and bool(row.get("pre_screen", True))
        query_goal = max(1, int(row.get("candidate_goal", per_query_goal)))
        candidates: list[dict[str, str]] = []
        supports_offset = _search_supports_offset(search)
        for page_number in range(max_pages if supports_offset else 1):
            offset = page_number * page_size
            try:
                if supports_offset:
                    titles = search(query, limit=page_size, offset=offset)
                else:
                    titles = search(query, limit=page_size)
            except Exception as exc:  # one search page must not stop the frontier
                LOGGER.warning(
                    "Could not search Wikipedia for %r at offset %d: %s",
                    query,
                    offset,
                    exc,
                )
                break
            for title in titles:
                if title.casefold() in excluded or title.casefold().startswith("list of "):
                    continue
                if any(item["title"].casefold() == title.casefold() for item in candidates):
                    continue
                if screen_candidates:
                    if pre_screen_stats is not None:
                        pre_screen_stats["checked"] += 1
                    try:
                        page = client.fetch_page(title)
                        entry = discovery_entry(title, page)
                    except Exception as exc:
                        LOGGER.debug("Could not pre-screen relation page %s: %s", title, exc)
                        if pre_screen_stats is not None:
                            pre_screen_stats["unavailable"] += 1
                        continue
                    expected_kind = RELATION_DISCOVERY_KINDS.get(relation_type)
                    has_signal = any(
                        link.get("relationship") == expected_kind
                        for link in entry.get("outbound_relation_links", [])
                    )
                    if not has_signal:
                        if pre_screen_stats is not None:
                            pre_screen_stats["rejected"] += 1
                        continue
                    if pre_screen_stats is not None:
                        pre_screen_stats["accepted"] += 1
                candidates.append(
                    {
                        "title": title,
                        "url": "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_")),
                        "discovered_from": f"wikipedia-search:{query}",
                        "entity_type": "Person",
                        "role": str(row.get("role", "person")),
                        "relation_type": relation_type,
                        "status": "candidate",
                    }
                )
                if len(candidates) >= query_goal:
                    break
            if len(candidates) >= query_goal or len(titles) < page_size:
                break
        if candidates:
            per_query.append(candidates)

    # MediaWiki full-text search can return concept, competition and music pages
    # even for football phrases. Resolve page titles to Wikidata in bulk and keep
    # humans before they consume crawl capacity. Test doubles and older clients
    # without this optional capability retain the previous behavior.
    filter_humans = getattr(client, "filter_human_titles", None)
    if callable(filter_humans) and per_query:
        searched_titles = list(dict.fromkeys(item["title"] for rows in per_query for item in rows))
        human_keys = {
            title.casefold()
            for title in filter_humans(searched_titles, require_football_occupation=True)
        }
        per_query = [
            [item for item in rows if item["title"].casefold() in human_keys] for rows in per_query
        ]
        per_query = [rows for rows in per_query if rows]

    result: list[dict[str, str]] = []
    seen = set(excluded)
    for index in range(max((len(rows) for rows in per_query), default=0)):
        for rows in per_query:
            if index >= len(rows):
                continue
            candidate = rows[index]
            key = candidate["title"].casefold()
            if key in seen:
                continue
            seen.add(key)
            result.append(candidate)
            if target_candidates and len(result) >= target_candidates:
                if pre_screen_stats is not None:
                    LOGGER.info("Relation pre-screen: %s", pre_screen_stats)
                return result
    if pre_screen_stats is not None:
        LOGGER.info("Relation pre-screen: %s", pre_screen_stats)
    return result


def discover_targeted_people_from_pages(
    client: MediaWikiClient,
    source_titles: list[str],
    agent_target: int | None = None,
    relation_target: int | None = None,
    exclude_titles: set[str] | None = None,
    discovery_index_path: str | Path | None = None,
    relation_types: Iterable[str] | None = None,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Discover agents and relation targets from a lightweight link index when available."""
    seen = {title.casefold() for title in (exclude_titles or set())}
    agents: list[dict[str, str]] = []
    related_by_kind: dict[str, list[dict[str, str]]] = {}
    selected_relations = (
        normalize_priority_relations(relation_types) if relation_types is not None else None
    )
    selected_kinds = (
        {RELATION_DISCOVERY_KINDS[relation] for relation in selected_relations}
        if selected_relations is not None
        else None
    )
    indexed_pages: dict[str, dict[str, object]] | None = None
    if discovery_index_path is not None:
        index, _ = ensure_discovery_index(
            client,
            source_titles,
            discovery_index_path,
            entry_builder=frontier_discovery_entry,
        )
        indexed_pages = index["pages"]
    for source_title in source_titles:
        try:
            if indexed_pages is not None:
                indexed_page = indexed_pages.get(source_title, {})
                agent_mentions = (
                    indexed_page.get("outbound_agent_links", []) if agent_target != 0 else []
                )
                relation_mentions = (
                    indexed_page.get("outbound_relation_links", []) if relation_target != 0 else []
                )
            else:
                page = client.fetch_page(source_title)
                html = str(page.get("html", ""))
                soup = BeautifulSoup(html, "html.parser")
                agent_mentions = parse_agent_mentions(html, soup) if agent_target != 0 else []
                relation_mentions = (
                    parse_relation_person_mentions(html, soup) if relation_target != 0 else []
                )
        except Exception as exc:  # a stale/missing cache entry must not stop the frontier
            LOGGER.debug("Could not discover targeted people from %s: %s", source_title, exc)
            continue
        for mention in agent_mentions:
            title = mention["title"].strip()
            key = title.casefold()
            if not title or key in seen:
                continue
            seen.add(key)
            agents.append(
                {
                    "title": title,
                    "url": mention["url"],
                    "discovered_from": source_title,
                    "entity_type": "Person",
                    "role": "agent",
                    "status": "candidate",
                }
            )
            if agent_target and len(agents) >= agent_target:
                break
        for mention in relation_mentions:
            title = mention["title"].strip()
            relationship = mention.get("relationship", "other")
            if selected_kinds is not None and relationship not in selected_kinds:
                continue
            key = title.casefold()
            if not title or key in seen:
                continue
            seen.add(key)
            related_by_kind.setdefault(relationship, []).append(
                {
                    "title": title,
                    "url": mention["url"],
                    "discovered_from": source_title,
                    "entity_type": "Person",
                    "role": mention["role"],
                    "relation_type": DISCOVERY_KIND_RELATIONS.get(relationship, ""),
                    "status": "candidate",
                }
            )
        agents_done = agent_target is not None and len(agents) >= agent_target
        # When relation endpoints are requested, scan every indexed page. Otherwise
        # abundant assistant mentions near the start of the alphabet starve rare
        # agent-transfer and conflict endpoints later in the corpus.
        if agents_done and relation_target == 0:
            break

    # Interleave each relation bucket by source biography. A long agent page can
    # list dozens of deals; source diversity ensures another agent's endpoint is
    # crawled before the first page consumes every reserved slot.
    for relationship, rows in related_by_kind.items():
        by_source: dict[str, list[dict[str, str]]] = {}
        for row in rows:
            by_source.setdefault(row["discovered_from"], []).append(row)
        interleaved: list[dict[str, str]] = []
        for index in range(max((len(items) for items in by_source.values()), default=0)):
            for items in by_source.values():
                if index < len(items):
                    interleaved.append(items[index])
        related_by_kind[relationship] = interleaved

    priority = (
        [RELATION_DISCOVERY_KINDS[relation] for relation in selected_relations]
        if selected_relations is not None
        else [
            "brokered_transfer",
            "represented_client",
            "conflict",
            "assistant",
            "tactical",
        ]
    )
    related: list[dict[str, str]] = []
    # Reserve two slots for the only still-empty ontology relation, then continue
    # round-robin so every sparse relation family receives crawl capacity.
    brokered = related_by_kind.get("brokered_transfer", []) if selected_relations is None else []
    related.extend(brokered[:2])
    offsets = {key: (2 if key == "brokered_transfer" else 0) for key in priority}
    while relation_target is None or len(related) < relation_target:
        added = False
        remaining_kinds = sorted(set(related_by_kind) - set(priority))
        for key in [*priority, *remaining_kinds]:
            rows = related_by_kind.get(key, [])
            index = offsets.get(key, 0)
            if index >= len(rows):
                continue
            related.append(rows[index])
            offsets[key] = index + 1
            added = True
            if relation_target and len(related) >= relation_target:
                break
        if not added:
            break
    if relation_target is not None:
        related = related[:relation_target]
    return agents, related


def discover_mixed_titles(
    client: MediaWikiClient,
    seed_path: str | Path,
    configured: list[str],
    limit: int,
    exclude_titles: set[str] | None = None,
    discovery_index_path: str | Path | None = None,
    priority_relations: Iterable[str] | None = None,
) -> tuple[list[str], dict[str, object]]:
    """Build the next crawl batch, excluding titles already present in the frontier."""
    excluded = {title.casefold() for title in (exclude_titles or set())}
    selected_relations = normalize_priority_relations(priority_relations)
    if selected_relations:
        return _discover_priority_relation_titles(
            client,
            seed_path,
            configured,
            limit,
            excluded,
            set(exclude_titles or set()),
            discovery_index_path,
            selected_relations,
        )
    base = merge_discovered_titles(
        [title for title in configured if title.casefold() not in excluded],
        [],
        limit,
    )
    if len(base) >= limit:
        return base, {
            "clubs": 0,
            "players": 0,
            "coaches": 0,
            "agents": 0,
            "relation_pages": 0,
        }

    remaining = limit - len(base)
    relation_page_budget = min(remaining, max(2, (limit * 3) // 10))
    relation_pages = discover_relation_search_candidates(
        client,
        seed_path,
        target_candidates=relation_page_budget,
        exclude_titles={*excluded, *base},
    )
    with_relation_pages = merge_discovered_titles(base, relation_pages, limit)
    remaining = limit - len(with_relation_pages)
    # Agent pages are rare and directly support the assignment's commercial relation.
    # Scan completed cached biographies to resolve endpoints linked by earlier pages.
    special_budget = min(remaining, max(2, (limit * 2) // 5))
    agent_budget = min(special_budget, max(1, limit // 10))
    relation_budget = max(0, special_budget - agent_budget)
    agent_sources = sorted(
        {*configured, *(exclude_titles or set())},
        key=str.casefold,
    )
    agents, related_people = discover_targeted_people_from_pages(
        client,
        agent_sources,
        agent_target=agent_budget,
        relation_target=relation_budget,
        exclude_titles={*excluded, *with_relation_pages},
        discovery_index_path=discovery_index_path,
    )
    with_special = merge_discovered_titles(with_relation_pages, [*agents, *related_people], limit)
    remaining = limit - len(with_special)
    season_page_budget = min(remaining, max(1, limit // 5))
    all_season_pages = discover_club_season_pages(
        client, seed_path, discovery_index_path=discovery_index_path
    )
    unseen_season_pages = [
        row
        for row in all_season_pages
        if row["title"].casefold() not in excluded
        and row["title"].casefold() not in {title.casefold() for title in with_special}
    ]
    selected_season_pages = unseen_season_pages[:season_page_budget]
    with_season_pages = merge_discovered_titles(with_special, selected_season_pages, limit)
    remaining = limit - len(with_season_pages)
    # Roughly 20% new club pages leaves most crawl capacity for people pages. Previously
    # crawled clubs remain discovery sources, but cannot consume a new batch slot.
    club_budget = min(remaining, max(1, limit // 5))
    all_clubs = discover_from_seasons(client, seed_path, discovery_index_path=discovery_index_path)
    selected_keys = {title.casefold() for title in with_season_pages}
    unseen_clubs = [
        row for row in all_clubs if row["title"].casefold() not in excluded | selected_keys
    ]
    selected_clubs = unseen_clubs[:club_budget]
    with_clubs = merge_discovered_titles(with_season_pages, selected_clubs, limit)

    discovery_sources = merge_discovered_titles(
        configured,
        [
            *[row for row in all_clubs if row["title"].casefold() in excluded],
            *selected_clubs,
            *selected_season_pages,
        ],
    )
    people_needed = max(0, limit - len(with_clubs))
    people = discover_people_from_clubs(
        client,
        discovery_sources,
        people_needed,
        exclude_titles={*excluded, *with_clubs},
        discovery_index_path=discovery_index_path,
    )

    # Remaining clubs are a fallback when a club has no parseable manager/squad links.
    all_candidates = [
        *relation_pages,
        *agents,
        *related_people,
        *selected_season_pages,
        *selected_clubs,
        *people,
        *unseen_clubs[club_budget:],
    ]
    titles = merge_discovered_titles(base, all_candidates, limit)
    selected = {title.casefold() for title in titles}
    counts = {
        "clubs": sum(row["title"].casefold() in selected for row in all_clubs),
        "players": sum(
            row["title"].casefold() in selected and row.get("role") == "player" for row in people
        ),
        "coaches": sum(
            row["title"].casefold() in selected and row.get("role") == "coach" for row in people
        )
        + sum(
            row["title"].casefold() in selected and row.get("role") == "coach"
            for row in related_people
        ),
        "agents": sum(row["title"].casefold() in selected for row in agents)
        + sum(
            row["title"].casefold() in selected and row.get("role") == "agent"
            for row in relation_pages
        ),
        "relation_pages": sum(row["title"].casefold() in selected for row in relation_pages),
    }
    return titles, counts


def _discover_priority_relation_titles(
    client: MediaWikiClient,
    seed_path: str | Path,
    configured: list[str],
    limit: int,
    excluded: set[str],
    completed_titles: set[str],
    discovery_index_path: str | Path | None,
    priority_relations: tuple[str, ...],
) -> tuple[list[str], dict[str, object]]:
    """Build a targeted batch without generic club or squad fallback candidates."""
    pre_screen_stats: dict[str, int] = {}
    relation_pages = discover_relation_search_candidates(
        client,
        seed_path,
        target_candidates=limit,
        exclude_titles=set(excluded),
        relation_types=priority_relations,
        require_relation_signal=True,
        pre_screen_stats=pre_screen_stats,
    )
    source_titles = sorted({*configured, *completed_titles}, key=str.casefold)
    _, related_people = discover_targeted_people_from_pages(
        client,
        source_titles,
        agent_target=0,
        relation_target=limit,
        exclude_titles={*excluded, *(row["title"] for row in relation_pages)},
        discovery_index_path=discovery_index_path,
        relation_types=priority_relations,
    )
    filter_humans = getattr(client, "filter_human_titles", None)
    if callable(filter_humans) and related_people:
        human_endpoint_keys = {
            title.casefold() for title in filter_humans([row["title"] for row in related_people])
        }
        related_people = [
            row for row in related_people if row["title"].casefold() in human_endpoint_keys
        ]

    candidates_by_relation: dict[str, list[dict[str, str]]] = {}
    for relation in priority_relations:
        search_rows = [row for row in relation_pages if row.get("relation_type") == relation]
        endpoint_rows = [row for row in related_people if row.get("relation_type") == relation]
        combined: list[dict[str, str]] = []
        for index in range(max(len(search_rows), len(endpoint_rows))):
            if index < len(search_rows):
                combined.append(search_rows[index])
            if index < len(endpoint_rows):
                combined.append(endpoint_rows[index])
        candidates_by_relation[relation] = combined

    titles: list[str] = []
    selected_keys: set[str] = set(excluded)
    selected_by_relation = {relation: 0 for relation in priority_relations}
    offsets = {relation: 0 for relation in priority_relations}
    while len(titles) < limit:
        added = False
        for relation in priority_relations:
            rows = candidates_by_relation[relation]
            while offsets[relation] < len(rows):
                row = rows[offsets[relation]]
                offsets[relation] += 1
                key = row["title"].casefold()
                if key in selected_keys:
                    continue
                selected_keys.add(key)
                titles.append(row["title"])
                selected_by_relation[relation] += 1
                added = True
                break
            if len(titles) >= limit:
                break
        if not added:
            break

    selected_title_keys = {title.casefold() for title in titles}
    return titles, {
        "clubs": 0,
        "players": 0,
        "coaches": sum(
            row["title"].casefold() in selected_title_keys and row.get("role") == "coach"
            for row in [*relation_pages, *related_people]
        ),
        "agents": 0,
        "relation_pages": sum(
            row["title"].casefold() in selected_title_keys for row in relation_pages
        ),
        "priority_relations": selected_by_relation,
        "pre_screen": pre_screen_stats,
    }
