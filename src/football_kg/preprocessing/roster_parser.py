import re

from bs4 import BeautifulSoup

from football_kg.preprocessing.text_cleaner import clean_text


_CLUB_SEASON_PAGE = re.compile(
    r"^(?P<start>\d{4})[–—-](?P<end>\d{2})\s+(?P<club>.+?)\s+season$",
    re.IGNORECASE,
)
_SENIOR_ROSTER_HEADINGS = {
    "players",
    "squad",
    "squad information",
    "first team",
    "first team squad",
    "first-team squad",
    "current squad",
    "season squad",
}


def season_page_context(title: str) -> tuple[str, str] | None:
    """Return (season_id, club title) for a Wikipedia club-season article."""
    match = _CLUB_SEASON_PAGE.match(title.strip())
    if match is None:
        return None
    return f"{match.group('start')}/{match.group('end')}", match.group("club").strip()


def parse_squad_tables(html: str, season_id: str, source_url: str) -> list[dict[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    rows: list[dict[str, str]] = []
    for table in soup.select("table.football-squad, table.wikitable"):
        heading = table.find_previous(["h2", "h3", "h4"])
        heading_text = (
            clean_text(heading.get_text(" ", strip=True)).casefold()
            if heading is not None
            else ""
        )
        if heading_text not in _SENIOR_ROSTER_HEADINGS:
            continue
        player_column: int | None = None
        for header_row in table.select("tr"):
            cells = header_row.find_all(["th", "td"], recursive=False)
            for index, cell in enumerate(cells):
                if cell.name == "th" and clean_text(
                    cell.get_text(" ", strip=True)
                ).casefold() in {"player", "name", "player name"}:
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
            player_anchor = cells[player_column].select_one("a[title]")
            if not player_anchor:
                continue
            title = player_anchor.get("title", "")
            if not title or title in {"Flag", "Association football positions"}:
                continue
            rows.append(
                {
                    "player_title": title,
                    "player_name": clean_text(player_anchor.get_text(" ", strip=True)),
                    "season_id": season_id,
                    "squad_level": "senior",
                    "roster_status": "candidate",
                    "source_url": source_url,
                }
            )
    unique = {(row["player_title"], row["season_id"]): row for row in rows}
    return list(unique.values())
