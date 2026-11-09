from bs4 import BeautifulSoup

from football_kg.preprocessing.text_cleaner import clean_text


def parse_squad_tables(html: str, season_id: str, source_url: str) -> list[dict[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    rows: list[dict[str, str]] = []
    for table in soup.select("table.wikitable"):
        headers = [clean_text(cell.get_text(" ", strip=True)).lower() for cell in table.select("tr th")]
        if not any(header in {"player", "name"} for header in headers):
            continue
        for row in table.select("tr"):
            player_anchor = row.select_one("th a[title], td a[title]")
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

