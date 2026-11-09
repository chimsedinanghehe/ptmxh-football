import logging
from pathlib import Path
from urllib.parse import quote

from bs4 import BeautifulSoup

from football_kg.config import load_yaml
from football_kg.ingestion.mediawiki_client import MediaWikiClient

LOGGER = logging.getLogger(__name__)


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


def discover_club_candidates(page: dict[str, object]) -> list[dict[str, str]]:
    """Find club links inside tables headed Teams/Clubs; output remains reviewable candidates."""
    soup = BeautifulSoup(str(page.get("html", "")), "html.parser")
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
) -> list[dict[str, str]]:
    titles = configured_titles(seed_path, "seasons")
    if limit:
        titles = titles[:limit]
    result: dict[str, dict[str, str]] = {}
    for title in titles:
        for candidate in discover_club_candidates(client.fetch_page(title)):
            result[candidate["title"]] = candidate
        if target_candidates and len(result) >= target_candidates:
            break
    return sorted(result.values(), key=lambda item: item["title"])


def discover_club_people_candidates(page: dict[str, object]) -> list[dict[str, str]]:
    """Find the current manager/head coach and current-squad players on a club page."""
    soup = BeautifulSoup(str(page.get("html", "")), "html.parser")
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
) -> list[dict[str, str]]:
    """Discover people round-robin across clubs so one squad cannot consume the limit."""
    per_club: list[list[dict[str, str]]] = []
    for title in club_titles:
        try:
            candidates = discover_club_people_candidates(client.fetch_page(title))
        except Exception as exc:  # one unavailable club must not stop seed discovery
            LOGGER.warning("Could not discover people from %s: %s", title, exc)
            continue
        if candidates:
            per_club.append(candidates)

    result: list[dict[str, str]] = []
    seen: set[str] = set()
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


def discover_mixed_titles(
    client: MediaWikiClient,
    seed_path: str | Path,
    configured: list[str],
    limit: int,
) -> tuple[list[str], dict[str, int]]:
    """Build a crawl set containing clubs plus their current players and coaches."""
    base = merge_discovered_titles(configured, [], limit)
    if len(base) >= limit:
        return base, {"clubs": 0, "players": 0, "coaches": 0}

    remaining = limit - len(base)
    # Roughly 20% new club pages leaves most crawl capacity for people pages. Existing
    # configured clubs are also used as discovery sources.
    club_budget = min(remaining, max(1, limit // 5))
    club_candidates = discover_from_seasons(
        client,
        seed_path,
        target_candidates=max(club_budget, remaining),
    )
    selected_clubs = club_candidates[:club_budget]
    with_clubs = merge_discovered_titles(base, selected_clubs, limit)

    discovery_sources = merge_discovered_titles(
        base,
        selected_clubs,
    )
    people_needed = max(0, limit - len(with_clubs))
    people = discover_people_from_clubs(client, discovery_sources, people_needed)

    # Remaining clubs are a fallback when a club has no parseable manager/squad links.
    all_candidates = [*selected_clubs, *people, *club_candidates[club_budget:]]
    titles = merge_discovered_titles(base, all_candidates, limit)
    selected = {title.casefold() for title in titles[len(base) :]}
    counts = {
        "clubs": sum(row["title"].casefold() in selected for row in club_candidates),
        "players": sum(
            row["title"].casefold() in selected and row.get("role") == "player" for row in people
        ),
        "coaches": sum(
            row["title"].casefold() in selected and row.get("role") == "coach" for row in people
        ),
    }
    return titles, counts
