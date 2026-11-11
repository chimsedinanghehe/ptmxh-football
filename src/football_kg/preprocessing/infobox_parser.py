import re
from typing import Any

from bs4 import BeautifulSoup

from football_kg.preprocessing.text_cleaner import clean_text
from football_kg.preprocessing.time_normalizer import normalize_season


YEAR_RANGE = re.compile(r"^(\d{4})(?:\s*[–—-]\s*(\d{2,4}|present))?$")


def parse_career_tables(
    html: str, soup: BeautifulSoup | None = None
) -> dict[str, list[dict[str, Any]]]:
    soup = soup or BeautifulSoup(html, "html.parser")
    result: dict[str, list[dict[str, Any]]] = {"senior_career": [], "managerial_career": []}
    table = soup.select_one("table.infobox")
    if not table:
        return result
    current: str | None = None
    for row in table.select("tr"):
        text = clean_text(row.get_text(" ", strip=True))
        lowered = text.lower()
        if "senior career" in lowered:
            current = "senior_career"
            continue
        if "managerial career" in lowered:
            current = "managerial_career"
            continue
        if any(cue in lowered for cue in ("youth career", "international career", "medal record")):
            current = None
            continue
        if not current:
            continue
        cells = row.find_all(["th", "td"], recursive=False)
        values = [clean_text(cell.get_text(" ", strip=True)) for cell in cells]
        if len(values) < 2:
            continue
        year_match = YEAR_RANGE.match(values[0])
        if not year_match:
            continue
        club_cell = cells[1]
        club = values[1]
        loan = "loan" in club.lower()
        club = re.sub(r"\s*\(loan\)\s*", "", club, flags=re.IGNORECASE).strip()
        anchor = club_cell.find("a")
        row_data: dict[str, Any] = {
            "years": values[0],
            "start_year": int(year_match.group(1)),
            "end_year": _end_year(year_match.group(1), year_match.group(2)),
            "club": club,
            "club_title": anchor.get("title") if anchor else None,
            "is_loan": loan,
            "temporal_granularity": "year",
        }
        result[current].append(row_data)
    return result


def infer_entity_type(
    html: str,
    career: dict[str, list[dict[str, Any]]] | None = None,
    soup: BeautifulSoup | None = None,
) -> str | None:
    """Infer only high-confidence Person/Club types from a Wikipedia infobox."""
    career = career or parse_career_tables(html, soup)
    if career.get("senior_career") or career.get("managerial_career"):
        return "Person"
    soup = soup or BeautifulSoup(html, "html.parser")
    table = soup.select_one("table.infobox")
    if table is None:
        return None
    labels = {
        clean_text(cell.get_text(" ", strip=True)).casefold()
        for cell in table.select("tr > th")
    }
    club_cues = {"founded", "ground", "capacity", "chairman", "owner", "league"}
    person_cues = {"date of birth", "place of birth", "position(s)", "height"}
    if len(labels & club_cues) >= 2:
        return "Club"
    if labels & person_cues:
        return "Person"
    return None


def infer_person_roles(
    html: str,
    career: dict[str, list[dict[str, Any]]] | None = None,
    soup: BeautifulSoup | None = None,
) -> list[str]:
    """Infer explicit football roles without treating every occupation as an agent."""
    career = career or parse_career_tables(html, soup)
    roles = set()
    if career.get("senior_career"):
        roles.add("player")
    if career.get("managerial_career"):
        roles.add("coach")
    soup = soup or BeautifulSoup(html, "html.parser")
    for row in soup.select("table.infobox tr"):
        heading = row.find("th", recursive=False)
        value = row.find("td", recursive=False)
        if heading is None or value is None:
            continue
        label = clean_text(heading.get_text(" ", strip=True)).casefold()
        text = clean_text(value.get_text(" ", strip=True)).casefold()
        if label in {"occupation", "profession"} and any(
            cue in text for cue in ("football agent", "sports agent", "player agent")
        ):
            roles.add("agent")
    # Some Wikipedia biographies contain an empty hatnote paragraph before the
    # actual lead. Use the first non-empty paragraph so explicit agent roles are
    # not silently lost (common on former-player/agent biographies).
    lead_text = next(
        (
            clean_text(paragraph.get_text(" ", strip=True))
            for paragraph in soup.select("p")[:5]
            if clean_text(paragraph.get_text(" ", strip=True))
        ),
        "",
    )
    if re.search(
        r"\b(?:football|sports|player) agent\b",
        lead_text,
        re.IGNORECASE,
    ):
        roles.add("agent")
    return sorted(roles)


def _end_year(start: str, end: str | None) -> int | None:
    if not end or end == "present":
        return None if end == "present" else int(start) + 1
    if len(end) == 2:
        value = (int(start) // 100) * 100 + int(end)
        return value + 100 if value < int(start) else value
    return int(end)


def parse_roster_season(value: str) -> str | None:
    return normalize_season(value.replace("–", "/"))
