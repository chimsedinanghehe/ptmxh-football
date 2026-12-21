"""Fast path tất định: câu hỏi mà luật nhận diện chắc chắn thì không cần gọi planner LLM.

Chỉ gồm các mẫu đã đo trên bộ eval (độ chính xác cao); mọi câu khác đi qua planner.
"""

from __future__ import annotations

import re

from football_kg.api.schemas import ChatClarification, ChatRequest, ChatTurn
from football_kg.chat import messages
from football_kg.chat.entity_resolution import (
    EntityNameIndex,
    _rule_name_matches,
    by_prominence,
    dominant_candidate,
    normalize,
)
from football_kg.chat.metric_queries import (
    Metric, named_metric, relative_metric, understand_metric_query,
)
from football_kg.chat.neo4j_repository import RetrievedEntity
from football_kg.chat.question_plan import QuestionPlan
from football_kg.config import ChatRetrievalSection


RELATIONSHIP_QUESTIONS = (
    re.compile(r"(.+?) (?:va|voi) (.+?) co (?:moi )?quan he (?:la )?gi"),
    re.compile(r"(?:moi )?quan he giua (.+?) (?:va|voi) (.+?) la gi"),
)
CLUB_TEAMMATE_QUESTION = re.compile(
    r"(.+?) (?:tung )?(?:thi dau|choi|da) (?:cung|chung)(?: voi)? ai "
    r"(?:o|tai|cho) (?:clb |cau lac bo )?(.+)"
)
CLUB_TEAMMATE_QUESTION = re.compile(
    r"(.+?) (?:tung )?(?:thi dau|choi|da) (?:cung|chung)(?: voi)? ai "
    r"(?:o|tai|cho) (?:clb |cau lac bo )?(.+)"
)

def _choose_candidate(
    mention: str, candidates: tuple[RetrievedEntity, ...], selected_id: str | None, limit: int,
) -> RetrievedEntity | ChatClarification:
    """Ứng viên người dùng đã chọn hoặc ứng viên nổi trội; nếu không có thì hỏi lại."""
    shown = by_prominence(candidates)[:limit]
    picked = next((item for item in shown if item.summary.entity_id == selected_id), None)
    picked = picked or dominant_candidate(candidates)
    if picked is None:
        return ChatClarification(mention=mention, choices=[item.summary for item in shown])
    return picked


def metric_comparison_plan(
    metric: Metric,
    payload: ChatRequest,
    index: EntityNameIndex,
    settings: ChatRetrievalSection,
    history: list[ChatTurn],
) -> QuestionPlan:
    matches = _rule_name_matches(payload.message, index, settings, fuzzy=False)
    if not matches:
        for turn in reversed(history):
            if turn.role == "user":
                matches = _rule_name_matches(turn.content, index, settings, fuzzy=False)
                if matches:
                    break

    selections = {normalize(item.mention): item.entity_id for item in payload.entity_selections}
    entities: dict[str, RetrievedEntity] = {}
    for match in matches:
        entity = _choose_candidate(
            match.mention, match.candidates, selections.get(match.mention), settings.entity_limit,
        )
        if isinstance(entity, ChatClarification):
            return QuestionPlan(clarification=entity)
        entities.setdefault(entity.summary.entity_id, entity)
    if not 2 <= len(entities) <= settings.entity_limit:
        return QuestionPlan(response_note=messages.ASK_COMPARISON_ENTITIES)
    return QuestionPlan(entities=list(entities.values()), metric_comparison=metric)


def _plan_named_pair(
    payload: ChatRequest,
    settings: ChatRetrievalSection,
    matches: dict[str, tuple[RetrievedEntity, ...]],
    plan: QuestionPlan,
) -> QuestionPlan | None:
    if settings.entity_limit < 2 or len(matches) != 2 or not all(matches.values()):
        return None

    selections = {normalize(item.mention): item.entity_id for item in payload.entity_selections}
    entities = []
    for mention, candidates in matches.items():
        entity = _choose_candidate(mention, candidates, selections.get(mention), settings.entity_limit)
        if isinstance(entity, ChatClarification):
            plan.clarification = entity
            return plan
        entities.append(entity)

    if entities[0].summary.entity_id == entities[1].summary.entity_id:
        return None
    plan.entities = entities
    return plan


def _explicit_relationship_plan(
    payload: ChatRequest,
    index: EntityNameIndex,
    settings: ChatRetrievalSection,
) -> QuestionPlan | None:
    question = re.sub(r"^(?:(?:vay|the|con)\s+)+", "", normalize(payload.message))
    for pattern in RELATIONSHIP_QUESTIONS:
        match = pattern.fullmatch(question)
        if match is not None:
            break
    else:
        return None

    matches = {
        mention: index.exact_names(mention, settings.entity_aliases)
        or index.display_name_fragments(mention)
        for mention in match.groups()
    }
    return _plan_named_pair(
        payload, settings, matches, QuestionPlan(semantic_intent="relationship", classified=True),
    )


def _explicit_club_teammate_plan(
    payload: ChatRequest,
    index: EntityNameIndex,
    settings: ChatRetrievalSection,
) -> QuestionPlan | None:
    match = CLUB_TEAMMATE_QUESTION.fullmatch(normalize(payload.message))
    intent = settings.relation_intents.get("teammates")
    if match is None or intent is None or "TEAMMATE_OF" not in intent.relation_types:
        return None

    player, club = match.groups()
    people = index.exact_names(player, settings.entity_aliases) or index.display_name_fragments(player)
    clubs = index.exact_names(club, settings.entity_aliases) or index.display_name_fragments(
        club, allow_short=True,
    )
    # Rank displayed choices only. The user still confirms an ambiguous name.
    matches = {
        player: tuple(item for item in people if item.summary.entity_type == "Person"),
        club: tuple(sorted(
            (item for item in clubs if item.summary.entity_type == "Club"),
            key=lambda item: (
                -(item.metrics.get("pagerank") or 0.0),
                item.summary.name.casefold(),
                item.summary.entity_id,
            ),
        )),
    }
    plan = QuestionPlan(
        semantic_intent="teammates", classified=True, wants_list=True,
        relation_types=set(intent.relation_types),
    )
    return _plan_named_pair(payload, settings, matches, plan)


def _metric_value_plan(
    payload: ChatRequest, index: EntityNameIndex, settings: ChatRetrievalSection,
) -> QuestionPlan | None:
    """"X có PageRank / bao nhiêu kết nối?" về đúng một thực thể: đọc thẳng chỉ số của nút.

    Planner có lúc hiểu câu này thành thống kê toàn đồ thị, rồi writer gán số cạnh của cả đồ
    thị (17.824) cho X, nên câu đủ rõ thì không để model chọn.
    """
    text = normalize(payload.message)
    metric = named_metric(text)
    if metric is None or not re.search(r"\bbao nhieu\b", text):
        return None
    matches = _rule_name_matches(payload.message, index, settings, fuzzy=False)
    if len(matches) != 1:
        return None
    selections = {normalize(item.mention): item.entity_id for item in payload.entity_selections}
    match = matches[0]
    entity = _choose_candidate(
        match.mention, match.candidates, selections.get(match.mention), settings.entity_limit,
    )
    if isinstance(entity, ChatClarification):
        return QuestionPlan(clarification=entity)
    return QuestionPlan(entities=[entity], metric_comparison=metric, classified=True)


def deterministic_plan(
    payload: ChatRequest,
    index: EntityNameIndex,
    settings: ChatRetrievalSection,
    history: list[ChatTurn],
) -> QuestionPlan | None:
    """Lập kế hoạch cho câu hỏi có đủ thông tin nhận diện bằng luật."""
    if re.search(r"\b(?:ty so|ghi bao nhieu ban|bao nhieu ban thang)\b", normalize(payload.message)):
        return QuestionPlan(response_note=messages.NO_MATCH_STATISTICS)
    if metric := relative_metric(payload.message):
        return metric_comparison_plan(metric, payload, index, settings, history)
    # Câu xếp hạng tự đủ nghĩa ("Top 5 cầu thủ có PageRank cao nhất?") không cần model;
    # history rỗng để câu nối tiếp thiếu tên chỉ số vẫn đi qua planner.
    named = len(_rule_name_matches(payload.message, index, settings, fuzzy=False))
    ranking, _ = understand_metric_query(payload.message, [], index, named_count=named)
    if ranking is not None:
        return QuestionPlan(metric_query=ranking, analytics_categories={ranking.metric}, classified=True)
    if plan := _metric_value_plan(payload, index, settings):
        return plan
    return _explicit_relationship_plan(payload, index, settings) or _explicit_club_teammate_plan(
        payload, index, settings,
    )
