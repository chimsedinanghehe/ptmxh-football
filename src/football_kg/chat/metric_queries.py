from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from football_kg.api.schemas import ChatTurn
from football_kg.chat.entity_resolution import EntityNameIndex, normalize


Metric = Literal["degree", "pagerank"]
MetricClarification = Literal["metric", "scope", "list"]
SMALLEST = re.compile(
    r"\b(?:thap nhat|nho nhat|it nhat|it ket noi nhat|tang dan|tu thap den cao)\b"
)
REVERSE_LIST = re.compile(r"\bdao (?:nguoc )?(?:thu tu|danh sach)\b")
TEAM_SCOPE = re.compile(r"\bdong doi cua\b")
TALLY_LOOKUP = re.compile(
    r"\b(?:(?:co (?:dung )?|dung )(\d{1,7}) (?:ket noi|lien ket)|(?:degree|bac) bang (\d{1,7}))\b",
)
NUMBERS = dict(zip("mot hai ba bon nam sau bay tam chin muoi".split(), range(1, 11), strict=True))


@dataclass(frozen=True)
class MetricQuery:
    metric: Metric
    descending: bool = False
    limit: int = 5
    exact_degree: int | None = None
    entity_type: Literal["Person", "Club"] | None = None
    players_only: bool = False
    teammates_of: str | None = None
    displayed_ids: tuple[str, ...] = ()


def named_metric(text: str) -> Metric | None:
    if re.search(r"\b(?:pagerank|page rank)\b", text):
        return "pagerank"
    if re.search(r"\b(?:degree|bac|(?:so|nhieu|it|bao nhieu) ket noi|ket noi nhat)\b", text):
        return "degree"
    return None


def relative_metric(question: str) -> Metric | None:
    """Recognize an explicit relative comparison to keep it out of global rankings."""
    text = normalize(question)
    if re.search(r"\b(?:lon|nho|cao|thap|nhieu|it) hon\b(?!\s+\d)", text):
        return named_metric(text)
    return None


def _named_ids(text: str, index: EntityNameIndex) -> tuple[str, ...]:
    matches = index.exact_spans(normalize(text).split(), min_length=3, ignored=set())
    if any(len(match.candidates) != 1 for match in matches):
        return ()
    return tuple(dict.fromkeys(match.candidates[0].summary.entity_id for match in matches))


def _teammate_id(text: str, index: EntityNameIndex) -> str | None:
    marker = TEAM_SCOPE.search(text)
    if marker is None:
        return None
    mention = re.split(r"\b(?:ai|co|nao|trong|theo|va|thi)\b", text[marker.end() :], maxsplit=1)[
        0
    ].strip()
    candidates = index.close_names(mention)
    return candidates[0].summary.entity_id if len(candidates) == 1 else None


def _limit(text: str, *, default: int) -> int:
    words = "|".join(NUMBERS)
    match = re.search(
        rf"\btop (\d{{1,3}})\b|\b(\d{{1,3}}|{words}) (?:nut|nguoi|cau thu|doi|clb)\b", text
    )
    if not match:
        return default
    raw = match.group(1) or match.group(2)
    return min(20, max(1, int(raw) if raw.isdecimal() else NUMBERS[raw]))


def understand_metric_query(
    question: str,
    history: list[ChatTurn],
    index: EntityNameIndex,
    *,
    named_count: int,
) -> tuple[MetricQuery | None, MetricClarification | None]:
    """Read explicit ranking, metric-value lookup and ordering requests."""
    text = normalize(question)
    previous_user = next((turn.content for turn in reversed(history) if turn.role == "user"), "")
    prior_text = normalize(previous_user)
    metric = named_metric(text)
    prior_metric = named_metric(prior_text)

    if REVERSE_LIST.search(text) and prior_metric:
        previous_answer = next(
            (turn.content for turn in reversed(history) if turn.role == "assistant"),
            "",
        )
        shown = []
        items = re.split(r"(?:^|\s)\d{1,2}[.)]\s+|^\s*[-*]\s+", previous_answer, flags=re.M)
        for item in items[1:]:
            identifiers = _named_ids(item, index)
            if len(identifiers) != 1:
                return None, "list"
            shown.append(identifiers[0])
        expected_limit = _limit(prior_text, default=0)
        if not shown and expected_limit:
            identifiers = _named_ids(previous_answer, index)
            if len(identifiers) == expected_limit:
                shown.extend(identifiers)
        if len(shown) < 2 or len(shown) != len(set(shown)) or len(shown) > 20:
            return None, "list"
        return MetricQuery(
            prior_metric, limit=len(shown), displayed_ids=tuple(reversed(shown))
        ), None

    players = bool(re.search(r"\bcau thu\b", text)) and named_count == 0
    entity_type: Literal["Person", "Club"] | None = None
    if players or re.search(r"\b(?:nguoi|nhan vat)\b", text):
        entity_type = "Person"
    elif re.search(r"\b(?:clb|cau lac bo|doi bong)\b", text):
        entity_type = "Club"
    lowest = bool(SMALLEST.search(text))
    highest_scoped = entity_type is not None and bool(
        re.search(
            r"\b(?:cao nhat|nhieu ket noi nhat|dung dau|(?:nguoi|cau thu|clb) dau|top)\b", text
        )
    )
    exact = TALLY_LOOKUP.search(text)
    if exact and named_count == 0:
        value = int(exact[1] or exact[2])
        return MetricQuery(
            "degree", limit=100, exact_degree=value, entity_type=entity_type, players_only=players
        ), None
    if not (lowest or highest_scoped):
        return None, None

    metric = metric or prior_metric
    if metric is None:
        return None, "metric" if "chi so" in text or highest_scoped else None

    teammate = None
    global_scope = bool(re.search(r"\b(?:toan mang|toan do thi|tat ca cac nut)\b", text))
    mentions_scope = TEAM_SCOPE.search(text) or (
        TEAM_SCOPE.search(prior_text) and re.search(r"\b(?:nhom do|so do|nhung nguoi do)\b", text)
    )
    if not global_scope and mentions_scope:
        teammate = _teammate_id(text if TEAM_SCOPE.search(text) else prior_text, index)
        if teammate is None:
            return None, "scope"
    elif not global_scope and re.search(r"\b(?:nhom do|so do|nhung nguoi do)\b", text):
        return None, "scope"
    elif named_count:
        # A question comparing named entities is not a snapshot-wide ranking.
        return None, None

    return MetricQuery(
        metric,
        descending=not lowest,
        limit=_limit(text, default=1),
        entity_type=entity_type,
        players_only=players,
        teammates_of=teammate,
    ), None
