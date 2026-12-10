import re
from typing import Any

from bs4 import BeautifulSoup

from football_kg.preprocessing.text_cleaner import clean_text
from football_kg.preprocessing.time_normalizer import normalize_season


YEAR_RANGE = re.compile(r"^(\d{4})(\s*[–—-]\s*(\d{2,4}|present)?)?$")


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
            "end_year": _end_year(
                year_match.group(1), open_range=bool(year_match.group(2)), end=year_match.group(3)
            ),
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


def _end_year(start: str, *, open_range: bool, end: str | None) -> int | None:
    """"2019" spans one season; "2019–" and "2019–present" are still running."""
    if end is None or end == "present":
        return None if open_range else int(start) + 1
    if len(end) == 2:
        value = (int(start) // 100) * 100 + int(end)
        return value + 100 if value < int(start) else value
    return int(end)


def parse_roster_season(value: str) -> str | None:
    return normalize_season(value.replace("–", "/"))


_ISO_IN_TEXT = re.compile(r"\((\d{4})-(\d{2})-(\d{2})\)")
_ISO_SPAN = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_MONTHS = {
    name: index
    for index, name in enumerate(
        (
            "january", "february", "march", "april", "may", "june", "july",
            "august", "september", "october", "november", "december",
        ),
        start=1,
    )
}
_MONTH = "(" + "|".join(_MONTHS) + ")"
_DAY_MONTH_YEAR = re.compile(rf"\b(\d{{1,2}}) {_MONTH} (\d{{4}})\b", re.IGNORECASE)
_MONTH_DAY_YEAR = re.compile(rf"\b{_MONTH} (\d{{1,2}}), (\d{{4}})\b", re.IGNORECASE)
_MONTH_YEAR = re.compile(rf"\b{_MONTH} (\d{{4}})\b", re.IGNORECASE)
_YEAR = re.compile(r"\b(1[89]\d{2}|20\d{2})\b")
_APPROXIMATE = re.compile(r"\b(?:c\.|circa|ca\.|about|before|after)|\?", re.IGNORECASE)
_METRES = re.compile(r"\b([12](?:\.\d{1,2})?)\s*m\b")
_CENTIMETRES = re.compile(r"\b(\d{3})\s*cm\b")
_FEET_INCHES = re.compile(r"\b(\d)\s*ft\s*(\d{1,2}(?:\.\d+)?)?\s*(?:in)?\b")
# Thousands separators seen in cached infoboxes: "29,778", "7.386", "30 000" (also NBSP).
_INTEGER = re.compile(r"\d{1,3}(?:[,. \u00a0\u202f]\d{3})+(?!\d)|\d+")
_LIST_SEPARATORS = re.compile(r"\s*(?:\n|,|/|;|\band\b)\s*")


def _partial_date(year: int, month: int = 0, day: int = 0) -> str | None:
    if not 1800 <= year <= 2100 or not 0 <= month <= 12 or not 0 <= day <= 31:
        return None
    if not month:
        return f"{year:04d}"
    if not day:
        return f"{year:04d}-{month:02d}"
    return f"{year:04d}-{month:02d}-{day:02d}"


def _visible(cell: Any) -> str:
    """Return the cell text a reader sees, minus citations and hidden microformats."""
    cell = BeautifulSoup(str(cell), "html.parser")
    for hidden in cell.select('sup.reference, .noprint, [style*="display:none"]'):
        hidden.decompose()
    for br in cell.find_all(["br", "hr"]):
        br.replace_with("\n")
    for item in cell.find_all("li"):
        item.append("\n")
    lines = [clean_text(line) for line in cell.get_text().split("\n")]
    return "\n".join(line.replace(" ,", ",") for line in lines if line)


def _prose_date(line: str) -> str | None:
    line = line.split("(")[0]
    if _APPROXIMATE.search(line):
        return None
    if match := _DAY_MONTH_YEAR.search(line):
        return _partial_date(int(match[3]), _MONTHS[match[2].casefold()], int(match[1]))
    if match := _MONTH_DAY_YEAR.search(line):
        return _partial_date(int(match[3]), _MONTHS[match[1].casefold()], int(match[2]))
    if match := _MONTH_YEAR.search(line):
        return _partial_date(int(match[2]), _MONTHS[match[1].casefold()])
    if match := _YEAR.search(line):
        return _partial_date(int(match[1]))
    return None


def _parse_date(cell: Any) -> str | None:
    """Earliest date in the cell, from ISO microformats and visible prose.

    Clubs list re-foundings in one cell ("1880 as St. Mark's ... 1894 as Manchester City");
    the earliest is the original founding. Among dates in the same year the most precise wins.
    """
    candidates = [
        _partial_date(*(int(part) for part in match.groups()))
        for match in (
            *(_ISO_SPAN.match(span.get_text(strip=True)) for span in cell.select("span.bday, span.dday")),
            *_ISO_IN_TEXT.finditer(cell.get_text(" ", strip=True)),
        )
        if match
    ]
    candidates += [_prose_date(line) for line in _visible(cell).split("\n")]
    dates = [value for value in candidates if value]
    return min(dates, key=lambda value: (value[:4], -len(value))) if dates else None


def _parse_height_cm(cell: Any) -> int | None:
    text = _visible(cell)
    if match := _METRES.search(text):
        value = round(float(match[1]) * 100)
    elif match := _CENTIMETRES.search(text):
        value = int(match[1])
    elif match := _FEET_INCHES.search(text):
        value = round((int(match[1]) * 12 + float(match[2] or 0)) * 2.54)
    else:
        return None
    return value if 140 <= value <= 230 else None


def _parse_capacity(cell: Any) -> int | None:
    """The first number is the stated total; later ones are breakdowns like "(969 seated)".

    A cell that labels capacities per ground ("Yankee Stadium: 28,743 ... Citi Field: 41,922")
    has no single total, so it yields nothing.
    """
    text = _visible(cell)
    match = _INTEGER.search(text)
    if match is None or ":" in text:
        return None
    return int(re.sub(r"\D", "", match[0]))


def _parse_text(cell: Any) -> str | None:
    return " ".join(_visible(cell).split("\n")) or None


def _parse_ground(cell: Any) -> str | None:
    """The ground's name is the first line; later lines are its town and region.

    Cells that list several grounds name no single current ground, so they yield nothing:
    headings ("Outdoor:", "List"), one line per era with years, more than three lines, or a
    qualified line ("Buffalo City Stadium (night games)"). A line that is only a "(note)" on
    the line above does not count.
    """
    text = _visible(cell)
    lines = text.split("\n")
    several = (
        ":" in text
        or len(lines) > 3
        or lines[0].casefold() == "list"
        or sum(bool(_YEAR.search(line)) for line in lines) >= 2
        or (len(lines) > 1 and any("(" in line and not line.startswith("(") for line in lines))
    )
    return None if several else lines[0].rstrip(",; ") or None


def _parse_league(cell: Any) -> str | None:
    """The linked league's article title ("Eredivisie"), not its display text or season notes."""
    anchor = cell.find("a", title=True)
    return anchor["title"] if anchor else _parse_text(cell)


_NATIONAL_TEAM = re.compile(r"\b(?:national|olympic)\b.*\b(?:team|squad)$", re.I)
# Everything from the first qualifier on is not part of the country's name.
_TEAM_QUALIFIER = re.compile(
    r"\s+(?:men's|national|olympic|under-?\d+|U-?\d+|B|amateur|youth|semi-professional)\b", re.I
)
_NOT_SENIOR = re.compile(r"\b(?:olympic|under-?\d+|U-?\d+|B|amateur|youth|semi-professional)\b", re.I)
_CAREER_HEADINGS = ("career", "medal record", "honours")


def _parse_nationality(table: Any) -> str | None:
    """Country of the most-capped senior national team (latest on a tie), else the latest youth one.

    Rows come from the infobox's "International career" block: years | linked team | caps | (goals).
    Only linked team titles are read, so an unlinked or club row never counts.
    """
    senior: dict[str, tuple[int, int]] = {}
    youth: list[tuple[int, str]] = []
    inside = False
    for row in table.find_all("tr"):
        if row.find_parent("table") is not table:
            continue
        heading = clean_text(row.get_text(" ", strip=True)).casefold()
        if "international career" in heading:
            inside = True
            continue
        cells = row.find_all(["th", "td"], recursive=False)
        if inside and len(cells) == 1 and any(cue in heading for cue in _CAREER_HEADINGS):
            break
        if not inside or len(cells) < 2:
            continue
        year = YEAR_RANGE.match(clean_text(cells[0].get_text(" ", strip=True)))
        anchor = cells[1].find("a", title=True)
        if not year or not anchor:
            continue
        start, title = int(year.group(1)), anchor["title"]
        if not _NATIONAL_TEAM.search(title):
            continue
        country = _TEAM_QUALIFIER.split(title, maxsplit=1)[0]
        if _NOT_SENIOR.search(title):
            youth.append((start, country))
        else:
            caps = re.search(r"\d+", cells[2].get_text()) if len(cells) > 2 else None
            total, latest = senior.get(country, (0, 0))
            senior[country] = (total + (int(caps[0]) if caps else 0), max(latest, start))
    if senior:
        return max(senior, key=lambda country: senior[country])
    return max(youth)[1] if youth else None


def _parse_list(cell: Any) -> list[str]:
    return [item for item in _LIST_SEPARATORS.split(_visible(cell)) if item]


def _parse_lines(cell: Any) -> list[str]:
    """One item per line; a line that is only a "(translation)" joins the line before it."""
    items: list[str] = []
    for line in _visible(cell).split("\n"):
        if line.startswith("(") and items:
            items[-1] = f"{items[-1]} {line}"
        elif line:
            items.append(line)
    return items


ProfileParser = tuple[str, Any]
PROFILE_LABELS: dict[str, dict[str, ProfileParser]] = {
    "Person": {
        "full name": ("full_name", _parse_text),
        "date of birth": ("birth_date", _parse_date),
        "place of birth": ("birth_place", _parse_text),
        "date of death": ("death_date", _parse_date),
        "place of death": ("death_place", _parse_text),
        "height": ("height_cm", _parse_height_cm),
        "position": ("positions", _parse_list),
        "positions": ("positions", _parse_list),
        "position(s)": ("positions", _parse_list),
    },
    "Club": {
        "full name": ("full_name", _parse_text),
        "nickname": ("nicknames", _parse_lines),
        "nicknames": ("nicknames", _parse_lines),
        "nickname(s)": ("nicknames", _parse_lines),
        "founded": ("founded", _parse_date),
        "ground": ("ground", _parse_ground),
        "stadium": ("ground", _parse_ground),
        "capacity": ("capacity", _parse_capacity),
        "league": ("league", _parse_league),
    },
}


def parse_infobox_profile(soup: BeautifulSoup, entity_type: str | None) -> dict[str, Any]:
    """Read whitelisted, time-stable profile fields from the page's first infobox.

    Keys are Entity field names. Missing or unparseable rows are left out.
    """
    labels = PROFILE_LABELS.get(entity_type or "")
    table = soup.select_one("table.infobox")
    if not labels or table is None:
        return {}
    profile: dict[str, Any] = {}
    for row in table.find_all("tr"):
        if row.find_parent("table") is not table:
            continue
        heading = row.find("th", recursive=False)
        cell = row.find("td", recursive=False)
        if heading is None or cell is None:
            continue
        spec = labels.get(clean_text(heading.get_text(" ", strip=True)).casefold())
        if spec is None or spec[0] in profile:
            continue
        field, parse = spec
        value = parse(cell)
        if value:
            profile[field] = value
    if entity_type == "Person" and (nationality := _parse_nationality(table)):
        profile["nationality"] = nationality
    return profile
