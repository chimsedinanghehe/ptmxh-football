import re
from dataclasses import dataclass
from datetime import date


SEASON_PATTERN = re.compile(r"^(?P<start>\d{4})[\-/–](?P<end>\d{2}|\d{4})$")


@dataclass(frozen=True)
class TimeValue:
    value: str
    granularity: str
    start: date | None = None
    end: date | None = None
    is_approximate: bool = False


def normalize_season(value: str) -> str | None:
    match = SEASON_PATTERN.match(value.strip())
    if not match:
        return None
    start = int(match.group("start"))
    raw_end = match.group("end")
    end = int(raw_end) if len(raw_end) == 4 else (start // 100) * 100 + int(raw_end)
    if end < start:
        end += 100
    if end != start + 1:
        return None
    return f"{start}/{str(end)[-2:]}"


def season_bounds(season: str) -> tuple[date, date]:
    normalized = normalize_season(season)
    if not normalized:
        raise ValueError(f"invalid season: {season}")
    year = int(normalized[:4])
    return date(year, 7, 1), date(year + 1, 7, 1)


def intervals_overlap(
    start_a: date | None, end_a: date | None, start_b: date | None, end_b: date | None
) -> bool:
    if None in (start_a, end_a, start_b, end_b):
        return False
    return max(start_a, start_b) < min(end_a, end_b)  # half-open intervals

