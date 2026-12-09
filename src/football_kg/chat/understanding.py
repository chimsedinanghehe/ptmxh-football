from __future__ import annotations

import json
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from football_kg.api.schemas import ChatClarification, ChatRequest, ChatTurn
from football_kg.chat import messages
from football_kg.chat.club_teammates import asks_for_shared_club
from football_kg.chat.conversation import PERSON_REFERENCE, _conversation_matches, _recent_user_person_pair
from football_kg.chat.entity_resolution import (
    EntityNameIndex,
    NameMatch,
    _rule_name_matches,
    by_prominence,
    contains_phrase,
    dominant_candidate,
    normalize,
)
from football_kg.chat.metric_queries import (
    TALLY_LOOKUP,
    Metric,
    MetricQuery,
    named_metric,
    relative_metric,
    understand_metric_query,
)
from football_kg.chat.neo4j_repository import RetrievedEntity
from football_kg.chat.question_plan import ANALYTICS_DETAIL_CATEGORY, AnalyticsDetail, QuestionPlan
from football_kg.chat.relation_scope import COUNTRY_CUES, RelationScope, relation_scope
from football_kg.chat.question_terms import _analytics_categories, _relation_types_for_question
from football_kg.config import ChatRetrievalSection


# Câu hỏi muốn liệt kê đầy đủ ("đội nào", "liệt kê"...), dùng cho nhánh rule-based.
LIST_REQUEST = re.compile(
    r"\b(?:(?:doi(?: bong)?|clb|cau lac bo|cau thu) nao|liet ke|chi ke"
    r"|nhung (?:moi )?quan he|quan he gi|la ai)\b"
)
ELLIPSIS = re.compile(r"\b(?:the con|vay con|con\b.*\bthi sao)\b")
PAIR_REFERENCE = re.compile(r"\b(?:hai nguoi do|ca hai|ho (?:cung|co))\b")
RANKING_CUE = re.compile(
    r"\b(?:pagerank|page rank|degree|bac|ket noi|lien ket|cao nhat|thap nhat|nhieu nhat|it nhat"
    r"|lon nhat|nho nhat|top|xep hang|dung dau|nguoc|tang dan|giam dan"
    r"|most|least|best|highest|lowest|rank|ranking|connected)\b"
)
RELATIONSHIP_QUESTIONS = (
    re.compile(r"(.+?) (?:va|voi) (.+?) co (?:moi )?quan he (?:la )?gi"),
    re.compile(r"(?:moi )?quan he giua (.+?) (?:va|voi) (.+?) la gi"),
)
CLUB_TEAMMATE_QUESTION = re.compile(
    r"(.+?) (?:tung )?(?:thi dau|choi|da) (?:cung|chung)(?: voi)? ai "
    r"(?:o|tai|cho) (?:clb |cau lac bo )?(.+)"
)


class SemanticMetric(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    metric: Literal["degree", "pagerank"]
    descending: bool = True
    limit: int = Field(default=5, ge=1, le=20)
    exact_degree: int | None = Field(default=None, ge=0, le=9_999_999)
    entity_type: Literal["Person", "Club"] | None = None
    players_only: bool = False
    teammate_scope: bool = False


class SemanticClassification(BaseModel):
    # Model nhỏ hay thêm trường lạ (chép cả key "country_keys" của input): bỏ qua, không hủy cả lượt.
    model_config = ConfigDict(extra="ignore", strict=True)

    intent: Annotated[str, StringConstraints(max_length=80)]
    entities: list[Annotated[str, StringConstraints(min_length=1, max_length=160)]] = Field(
        default_factory=list, max_length=3,
    )
    # Model nhỏ hay chép cả danh sách tên từ câu trả lời trước vào đây; planner chỉ giữ
    # tên người dùng tự loại ("bỏ X"), nên giới hạn rộng để không bỏ cả lượt phân loại.
    excluded_entities: list[Annotated[str, StringConstraints(min_length=1, max_length=160)]] = Field(
        default_factory=list, max_length=30,
    )
    start_year: int | None = Field(default=None, ge=1800, le=2100)
    end_year: int | None = Field(default=None, ge=1800, le=2100)
    country: str | None = None
    result_limit: int | None = Field(default=None, ge=1, le=20)
    wants_list: bool = False
    time_question: bool = False
    shared: bool = False
    source_number: int | None = Field(default=None, ge=1, le=20)
    compare_tenures: Literal["overlap", "start_year"] | None = None
    ranking: SemanticMetric | None = None
    comparison_metric: Metric | None = None
    analytics_detail: AnalyticsDetail | None = None
    seasons: list[Annotated[str, StringConstraints(pattern=r"^(?:19|20)\d{2}/\d{2}$")]] = Field(
        default_factory=list, max_length=10,
    )


def parse_classification(raw: str) -> SemanticClassification:
    """Đọc output classifier. Trường tùy chọn sai kiểu hoặc ngoài miền bị bỏ riêng trường đó;
    chỉ khi intent hay danh sách thực thể hỏng thì cả lượt phân loại mới bị loại."""
    json_text = re.sub(r"\A```(?:json)?\s*|\s*```\Z", "", raw, flags=re.IGNORECASE)
    fields = json.loads(json_text)
    if not isinstance(fields, dict):
        raise ValueError("Classifier output is not a JSON object")
    # null nghĩa là bỏ trống, model nhỏ hay ghi "seasons": null cho trường không dùng.
    fields = {key: value for key, value in fields.items() if value is not None}
    while True:
        try:
            return SemanticClassification.model_validate(fields)
        except ValidationError as exc:
            invalid = {error["loc"][0] for error in exc.errors() if error["loc"]}
            if invalid & {"intent", "entities"} or not invalid & fields.keys():
                raise
            fields = {key: value for key, value in fields.items() if key not in invalid}


SPECIAL_INTENTS = {
    "relationship": "General connections between named entities",
    "path": "A path or chain between two entities, possibly excluding named intermediates",
    "shared_club": "Clubs where both named people played",
    "teammate_count": "Number of distinct teammates per named player or across the graph",
    "snapshot_date": "How current the data is or when the snapshot was created",
    "match_statistics": "Match scores or goal statistics, which the graph does not store",
    "metric_ranking": "Rank nodes by degree or PageRank, or look up an exact degree",
    "compare_metric": "Compare degree or PageRank among specific entities named by the user",
    "reverse_ranking": "Reverse the ordered ranking shown in the previous answer",
    "metric_unspecified": "Ranking or influence without enough information to choose a metric",
    "ambiguous_person": "A follow-up refers to a person but multiple people fit",
    "ambiguous_club": "A follow-up refers to a club but multiple clubs fit",
    "unknown": "Unrelated or unsupported request",
}


def classifier_input(
    question: str, settings: ChatRetrievalSection, history: list[ChatTurn] | None = None,
) -> str:
    intents = {key: sorted(value.terms) for key, value in settings.relation_intents.items()}
    intents.update(
        {f"analytics:{key}": sorted(value) for key, value in settings.analytics_intents.items()}
    )
    intents.update(SPECIAL_INTENTS)
    return json.dumps({
        "allowed_intents": intents, "question": question,
        "country_keys": list(COUNTRY_CUES),
        "history": [turn.model_dump() for turn in (history or [])],
    }, ensure_ascii=False)


def plan_from_semantic(
    semantic: SemanticClassification,
    payload: ChatRequest,
    index: EntityNameIndex,
    settings: ChatRetrievalSection,
    history: list[ChatTurn],
) -> QuestionPlan:
    if plan := deterministic_plan(payload, index, settings, history):
        return plan
    question = normalize(payload.message)
    if semantic.intent in {"metric_ranking", "reverse_ranking"} and semantic.ranking is None:
        if metric := named_metric(question):
            semantic = semantic.model_copy(update={"ranking": SemanticMetric(metric=metric)})
    semantic = _validate_semantic(semantic, settings)
    intent, semantic, metric = _interpret_semantic_intent(semantic, question, settings, history)
    if intent == "compare_metric":
        if metric := metric or semantic.comparison_metric:
            return metric_comparison_plan(metric, payload, index, settings, history)
        return QuestionPlan(metric_clarification="metric")
    plan = QuestionPlan(semantic_intent=intent, classified=intent != "unknown")
    if intent == "unknown":
        if (
            re.search(r"\b(?:bao nhieu|may|ngan nhat)\b", question)
            and re.search(r"\b(?:duong|buoc)\b", question)
            and re.search(r"\b(?:noi|lien ket)\b", question)
        ):
            fallback = understand_question(payload, index, settings, history)
            if fallback.clarification:
                return fallback
            if len(fallback.entities) == 2:
                return QuestionPlan(entities=fallback.entities, semantic_intent="path", classified=True)
        plan.response_note = messages.UNSUPPORTED_REQUEST
        return plan
    if intent in settings.relation_intents:
        plan.relation_types = set(settings.relation_intents[intent].relation_types)
    elif intent.startswith("analytics:"):
        plan.analytics_categories.add(intent.removeprefix("analytics:"))

    # Bộ lọc (năm, mùa, loại trừ, quốc gia, số lượng) chỉ hợp lệ khi người dùng tự viết ra;
    # model nhỏ hay chép chúng từ câu trả lời trước của trợ lý.
    user_text = normalize(" ".join([
        payload.message, *(turn.content for turn in history if turn.role == "user"),
    ]))
    # Model nhỏ dùng excluded_entities cho cả vế phủ định ("không chơi cho Chelsea") và tên
    # quốc gia, nên chỉ nhận tên đứng sau một từ loại trừ người dùng tự viết.
    excluded = [
        raw for raw in semantic.excluded_entities
        if re.search(rf"\b(?:bo|tru|ngoai|khong di qua) {re.escape(normalize(raw))}\b", user_text)
    ]
    years, seasons = _confirmed_dates(semantic, user_text)
    if not _resolve_semantic_entities(
        plan, semantic, payload, question, excluded, index, settings, history,
    ):
        return plan
    plan.scope = _semantic_scope(semantic, user_text, years, intent, len(plan.entities))
    plan.wants_list = semantic.wants_list or bool(LIST_REQUEST.search(question))
    plan.seasons = seasons
    plan.analytics_detail = semantic.analytics_detail if intent == semantic.intent else None
    plan.compare_tenures = semantic.compare_tenures
    if plan.compare_tenures:
        plan.relation_types = {"PLAYED_FOR"}
    plan.teammate_counts = intent == "teammate_count"
    plan.snapshot_date_requested = intent == "snapshot_date"
    plan.response_note = {
        "match_statistics": messages.NO_MATCH_STATISTICS,
        "ambiguous_person": messages.ASK_WHICH_PERSON,
        "ambiguous_club": messages.ASK_WHICH_CLUB,
    }.get(intent)
    if intent == "metric_unspecified":
        plan.metric_clarification = "metric"
    _apply_semantic_source(plan, semantic.source_number, question, history)
    if intent in {"metric_ranking", "reverse_ranking"} and (ranking := semantic.ranking):
        _apply_semantic_ranking(plan, ranking, question, index, settings, history)
    return plan


def _validate_semantic(
    semantic: SemanticClassification, settings: ChatRetrievalSection,
) -> SemanticClassification:
    """Intent sai thì loại cả lượt; trường phụ mâu thuẫn thì chỉ bỏ trường đó."""
    intent = semantic.intent
    analytics_key = intent.removeprefix("analytics:")
    if intent not in SPECIAL_INTENTS and intent not in settings.relation_intents and not (
        intent.startswith("analytics:") and analytics_key in settings.analytics_intents
    ):
        raise ValueError("Invalid semantic intent")
    ranking_intent = intent in {"metric_ranking", "reverse_ranking"}
    if ranking_intent and semantic.ranking is None:
        raise ValueError("Ranking intent without ranking parameters")
    dropped: dict[str, None] = {}
    if semantic.start_year and semantic.end_year and semantic.start_year > semantic.end_year:
        dropped |= {"start_year": None, "end_year": None}
    if semantic.country is not None and semantic.country not in COUNTRY_CUES:
        dropped["country"] = None
    if semantic.ranking is not None and not ranking_intent:
        dropped["ranking"] = None
    if semantic.analytics_detail is not None and intent != (
        f"analytics:{ANALYTICS_DETAIL_CATEGORY[semantic.analytics_detail]}"
    ):
        dropped["analytics_detail"] = None
    return semantic.model_copy(update=dropped) if dropped else semantic


def _interpret_semantic_intent(
    semantic: SemanticClassification,
    question: str,
    settings: ChatRetrievalSection,
    history: list[ChatTurn],
) -> tuple[str, SemanticClassification, Metric | None]:
    # Từ khóa của người dùng chỉ đè intent model đã chọn khi có lịch sử: lỗi chúng sửa là
    # model mang intent của lượt trước sang. Câu mở đầu thì tin model, vì từ khóa không dấu
    # dễ trùng nhau ("đã cho" và "đá cho", "dẫn dắt" cho cả CLB lẫn cầu thủ).
    intent = semantic.intent
    written = _written_relations(question, settings) if history else set()
    metric = named_metric(question)
    unasked_ranking = semantic.ranking is not None and not RANKING_CUE.search(question)
    unasked_comparison = intent == "compare_metric" and metric is None
    if len(written) == 1 and (intent in settings.relation_intents or unasked_ranking or unasked_comparison):
        intent = written.pop()
    elif history and not written and intent in settings.relation_intents and any(
        contains_phrase(question, normalize(term)) for term in settings.general_relation_terms
    ):
        # "Anh ấy có những mối quan hệ gì?" hỏi mọi quan hệ, không riêng một loại.
        intent = "relationship"
    elif not written and intent in settings.relation_intents and ELLIPSIS.search(question):
        # "Còn Mourinho thì sao?" hỏi lại quan hệ người dùng viết ở câu gần nhất có quan hệ.
        for turn in reversed(history):
            if turn.role == "user" and (earlier := _written_relations(normalize(turn.content), settings)):
                intent = earlier.pop() if len(earlier) == 1 else intent
                break
    elif intent == "unknown" and (who := re.fullmatch(r"(\w+(?: \w+){0,3}) la ai", question)):
        # "Rivlado là ai?": hỏi về một người, model nhỏ không xếp được vào intent nào.
        intent = "relationship"
        if not semantic.entities:
            semantic = semantic.model_copy(update={"entities": [who[1]]})
    elif unasked_comparison and not re.search(r"\bso sanh\b", question):
        raise ValueError("Comparison requested without a metric or comparison word")
    elif history and not written and len(asked := _written_analytics(question, settings)) == 1 and (
        intent.startswith("analytics:") or unasked_ranking
    ):
        # "Thế còn số đỉnh?" hỏi tổng quan đồ thị dù model giữ chỉ số của câu trước.
        intent = asked.pop()
    elif unasked_ranking:
        raise ValueError("Ranking requested without a ranking word")
    if intent == "teammates" and re.search(r"\bbao nhieu\b", question) and "chung" not in question:
        intent = "teammate_count"
    return intent, semantic, metric


def _confirmed_dates(
    semantic: SemanticClassification, user_text: str,
) -> tuple[tuple[int | None, int | None] | None, tuple[str, ...]]:
    user_years = {int(year) for year in re.findall(r"\b(?:18|19|20)\d{2}\b", user_text)}
    start_year, end_year = (
        year if year is not None and user_years & {year - 1, year, year + 1} else None
        for year in (semantic.start_year, semantic.end_year)
    )
    seasons = tuple(
        season for season in semantic.seasons
        if user_years & {int(season[:4]), int(season[:4]) + 1}
    )
    return ((start_year, end_year) if start_year or end_year else None), seasons


def _written_span(mention: str, text: str, settings: ChatRetrievalSection) -> str | None:
    """Phần dài nhất của tên model trả về mà người dùng thật sự đã gõ.

    Model hay viết đầy đủ tên ("Mohamed Salah") trong khi người dùng chỉ gõ "Salah".
    """
    if contains_phrase(text, mention):
        return mention
    words = mention.split()
    ignore = {normalize(term) for term in settings.stopwords}
    for size in range(len(words) - 1, 0, -1):
        for start in range(len(words) - size + 1):
            span = " ".join(words[start:start + size])
            if len(span) >= 3 and span not in ignore and contains_phrase(text, span):
                return span
    return None


def _spelled_out(
    mention: str,
    candidates: tuple[RetrievedEntity, ...],
    question: str,
    index: EntityNameIndex,
    settings: ChatRetrievalSection,
) -> RetrievedEntity | None:
    """Ứng viên mà câu hỏi đã gọi bằng một tên dài hơn ("Ronaldo người Bồ Đào Nha")."""
    ids = {item.summary.entity_id: item for item in candidates}
    spelled = {
        match.candidates[0].summary.entity_id
        for match in _rule_name_matches(question, index, settings, fuzzy=False)
        if len(match.candidates) == 1 and match.candidates[0].summary.entity_id in ids
        and contains_phrase(normalize(match.mention), mention)
    }
    return ids[spelled.pop()] if len(spelled) == 1 else None


def _resolve_semantic_entities(
    plan: QuestionPlan,
    semantic: SemanticClassification,
    payload: ChatRequest,
    question: str,
    excluded: list[str],
    index: EntityNameIndex,
    settings: ChatRetrievalSection,
    history: list[ChatTurn],
) -> bool:
    intent = plan.semantic_intent
    text = normalize(" ".join([payload.message, *(turn.content for turn in history)]))
    history_text = normalize(" ".join(turn.content for turn in history if turn.role == "user"))
    selected = {normalize(item.mention): item.entity_id for item in payload.entity_selections}
    # Người dùng đã gõ tên mà không nhắc lại ai ("anh ấy", "còn ... thì sao"): chỉ tra
    # những tên trong câu, không kéo thêm người từ lượt trước.
    mentions = [raw for raw in semantic.entities if contains_phrase(question, normalize(raw))]
    if not mentions or PERSON_REFERENCE.search(question) or PAIR_REFERENCE.search(question) or (
        ELLIPSIS.search(question)
    ):
        mentions = semantic.entities
    resolved: dict[str, RetrievedEntity] = {}
    for raw in dict.fromkeys([*mentions, *excluded]):
        mention = _written_span(normalize(raw), text, settings)
        if not mention:
            raise ValueError("Semantic mention is absent from the conversation")
        candidates = (
            index.exact_names(mention, settings.entity_aliases, allow_fragments=True)
            or index.close_names(mention)
        )
        if not candidates:
            plan.missing_mention = raw
            return False
        shown = by_prominence(candidates)[:settings.entity_limit]
        chosen = next(
            (candidate for candidate in shown if candidate.summary.entity_id == selected.get(mention)),
            None,
        )
        if len(candidates) > 1 and chosen is None:
            chosen = _spelled_out(mention, candidates, payload.message, index, settings)
        if len(candidates) > 1 and chosen is None:
            # "Quay lại Ronaldo": hội thoại đã gọi đúng một ứng viên bằng tên đầy đủ.
            earlier = [item for item in candidates if contains_phrase(history_text, normalize(item.summary.name))]
            chosen = earlier[0] if len(earlier) == 1 else dominant_candidate(candidates)
        if len(candidates) > 1 and chosen is None:
            plan.clarification = ChatClarification(
                mention=mention, choices=[item.summary for item in shown],
            )
            return False
        resolved[raw] = chosen or shown[0]
    plan.excluded_ids = {resolved[raw].summary.entity_id for raw in excluded}
    entities = {resolved[raw].summary.entity_id: resolved[raw] for raw in mentions}
    plan.entities = list(entities.values())[:settings.entity_limit]
    if intent in {"teammates", "shared_club"} and PAIR_REFERENCE.search(question):
        people = [item for item in plan.entities if item.summary.entity_type == "Person"]
        if len(people) == 1:
            pair = _recent_user_person_pair(history, index, settings, selected)
            other_entities = [item for item in plan.entities if item.summary.entity_type != "Person"]
            if (
                any(item.summary.entity_id == people[0].summary.entity_id for item in pair)
                and len(pair) + len(other_entities) <= settings.entity_limit
            ):
                plan.entities = [*pair, *other_entities]
            else:
                plan.response_note = messages.ASK_WHICH_PERSON
                return False
    written_people = [
        raw for raw in mentions
        if contains_phrase(question, normalize(raw)) and resolved[raw].summary.entity_type == "Person"
    ]
    if PERSON_REFERENCE.search(question) and not (written_people or PAIR_REFERENCE.search(question)):
        # "Ông ấy" trỏ tới người đang được hỏi, không phải một cái tên trong danh sách
        # trợ lý vừa liệt kê; luật tìm người đó trong hội thoại.
        others = [item for item in plan.entities if item.summary.entity_type != "Person"]
        fallback = understand_question(payload, index, settings, history)
        people = [item for item in fallback.entities if item.summary.entity_type == "Person"]
        found = not (fallback.clarification or fallback.response_note) and len(people) == 1
        if found and len(others) < settings.entity_limit:
            plan.entities = [people[0], *others]
        elif not any(item.summary.entity_type == "Person" for item in plan.entities):
            plan.clarification = fallback.clarification
            plan.response_note = fallback.response_note or messages.ASK_WHICH_PERSON
            return False
    if (
        intent in {"teammates", "played_for_club", "managed_club", "transfers", "loans"}
        and settings.entity_limit >= 2
        and len(plan.entities) == 1 and plan.entities[0].summary.entity_type == "Person"
    ):
        # Model nhỏ hay bỏ CLB người dùng nêu trong câu ("Ở PSG anh ấy chơi cùng ai?").
        named = understand_question(payload, index, settings, []).entities
        clubs = [
            item for item in named
            if item.summary.entity_type == "Club" and item.summary.entity_id not in plan.excluded_ids
        ]
        if len(clubs) == 1:
            plan.entities.append(clubs[0])
    return True


def _semantic_scope(
    semantic: SemanticClassification,
    user_text: str,
    years: tuple[int | None, int | None] | None,
    intent: str,
    entity_count: int,
) -> RelationScope:
    country = ()
    if semantic.country:
        country_cues = COUNTRY_CUES[semantic.country]
        if any(contains_phrase(user_text, cue) for cue in (semantic.country, *country_cues)):
            country = country_cues
    result_limit = semantic.result_limit
    if result_limit is not None:
        number_words = ("mot", "hai", "ba", "bon", "nam", "sau", "bay", "tam", "chin", "muoi")
        limit_labels = [str(result_limit)]
        if result_limit <= len(number_words):
            limit_labels.append(number_words[result_limit - 1])
        if not any(contains_phrase(user_text, label) for label in limit_labels):
            result_limit = None
    return RelationScope(
        years=years,
        country=country,
        result_limit=result_limit,
        shared=entity_count == 2 and (semantic.shared or intent == "shared_club"),
        needs_neighbors=bool(country or semantic.compare_tenures or intent in {"loans", "transfers"}),
        time_question=semantic.time_question or semantic.compare_tenures is not None,
    )


def _apply_semantic_source(
    plan: QuestionPlan, source_number: int | None, question: str, history: list[ChatTurn],
) -> None:
    if source_number is not None and re.search(r"\bnguon\b", question):
        clubs = [item.summary.name for item in plan.entities if item.summary.entity_type == "Club"]
        prior_answer = next((turn.content for turn in reversed(history) if turn.role == "assistant"), "")
        previous_end = 0
        for marker in re.finditer(r"\[([\d,\s]+)\]", prior_answer):
            numbers = {int(value) for value in re.findall(r"\d+", marker[1])}
            segment = normalize(prior_answer[previous_end:marker.start()])
            previous_end = marker.end()
            if source_number in numbers and len(clubs) == 1 and contains_phrase(segment, normalize(clubs[0])):
                plan.history_source = (source_number, clubs[0])
                break
        if plan.history_source is None:
            plan.response_note = messages.ASK_WHICH_SOURCE


def _apply_semantic_ranking(
    plan: QuestionPlan,
    ranking: SemanticMetric,
    question: str,
    index: EntityNameIndex,
    settings: ChatRetrievalSection,
    history: list[ChatTurn],
) -> None:
    teammates_of = None
    if ranking.teammate_scope:
        if len(plan.entities) != 1 or plan.entities[0].summary.entity_type != "Person":
            plan.metric_clarification = "scope"
            return
        teammates_of = plan.entities[0].summary.entity_id
    if ranking.exact_degree is not None and ranking.metric != "degree":
        raise ValueError("Exact degree requires the degree metric")
    displayed_ids: tuple[str, ...] = ()
    if plan.semantic_intent == "reverse_ranking":
        prior_answer = next((turn.content for turn in reversed(history) if turn.role == "assistant"), "")
        items = re.split(r"(?:^|\s)\d{1,2}[.)]\s+|^\s*[-*]\s+", prior_answer, flags=re.M)
        shown = []
        for item in items[1:]:
            matches = _rule_name_matches(item, index, settings, fuzzy=False)
            if len(matches) != 1 or len(matches[0].candidates) != 1:
                break
            shown.append(matches[0].candidates[0].summary.entity_id)
        if len(shown) != len(items) - 1 or not 2 <= len(set(shown)) == len(shown) <= 20:
            plan.metric_clarification = "list"
            return
        displayed_ids = tuple(reversed(shown))
    # Model nhỏ hay bỏ bộ lọc mà người dùng đã viết rõ ("top 5 cầu thủ").
    players_only, entity_type = ranking.players_only, ranking.entity_type
    if re.search(r"\bcau thu\b", question):
        players_only, entity_type = True, "Person"
    elif re.search(r"\b(?:clb|cau lac bo|doi bong)\b", question):
        players_only, entity_type = False, "Club"
    plan.metric_query = MetricQuery(
        ranking.metric, descending=ranking.descending,
        limit=len(displayed_ids) or (100 if ranking.exact_degree is not None else ranking.limit),
        exact_degree=ranking.exact_degree, entity_type=entity_type,
        players_only=players_only, teammates_of=teammates_of,
        displayed_ids=displayed_ids,
    )


def _written_relations(question: str, settings: ChatRetrievalSection) -> set[str]:
    return {
        key for key, value in settings.relation_intents.items()
        if any(contains_phrase(question, term) for term in value.terms)
    }


def _written_analytics(question: str, settings: ChatRetrievalSection) -> set[str]:
    return {
        f"analytics:{key}" for key, terms in settings.analytics_intents.items()
        if any(contains_phrase(question, term) for term in terms)
    }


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
    # history rỗng để câu nối tiếp thiếu tên chỉ số vẫn đi qua classifier.
    named = len(_rule_name_matches(payload.message, index, settings, fuzzy=False))
    ranking, _ = understand_metric_query(payload.message, [], index, named_count=named)
    if ranking is not None:
        return QuestionPlan(metric_query=ranking, analytics_categories={ranking.metric}, classified=True)
    return _explicit_relationship_plan(payload, index, settings) or _explicit_club_teammate_plan(
        payload, index, settings,
    )


def understand_question(
    payload: ChatRequest,
    index: EntityNameIndex,
    settings: ChatRetrievalSection,
    history: list[ChatTurn],
) -> QuestionPlan:
    if plan := deterministic_plan(payload, index, settings, history):
        return plan
    question = payload.message
    normalized = normalize(question)
    if re.search(r"\b(?:nut|nguoi|clb) nao\b", normalized) and TALLY_LOOKUP.search(normalized):
        metric, _ = understand_metric_query(question, history, index, named_count=0)
        if metric:
            return QuestionPlan(metric_query=metric, analytics_categories={"degree"})
    if contains_phrase(normalized, "anh huong nhat") and not _analytics_categories(question, settings):
        return QuestionPlan(metric_clarification="metric")
    plan = QuestionPlan(
        relation_types=_relation_types_for_question(question, settings),
        analytics_categories=_analytics_categories(question, settings),
    )
    generic = any(
        contains_phrase(normalized, normalize(term))
        for term in settings.general_relation_terms
        if normalize(term)
    )
    plan.classified = bool(plan.relation_types or plan.analytics_categories or generic)
    matches = _rule_name_matches(
        question,
        index,
        settings,
        fuzzy=not plan.analytics_categories and plan.classified,
    )

    selected = {normalize(item.mention): item.entity_id for item in payload.entity_selections}
    words = normalized.split()
    ignore = {normalize(term) for term in settings.stopwords | set(settings.query_expansions)}
    for raw in selected:
        mention = normalize(raw)
        if not mention or mention in ignore or not contains_phrase(normalized, mention):
            continue
        parts = mention.split()
        start = next(i for i in range(len(words)) if words[i : i + len(parts)] == parts)
        end = start + len(parts)
        if any(start < item.end and item.start < end for item in matches):
            continue
        candidates = index.exact_names(mention, settings.entity_aliases, allow_fragments=True) or index.close_names(mention)
        if mention in selected and selected[mention] not in {
            item.summary.entity_id
            for item in candidates[: settings.entity_limit]
            if len(candidates) > 1
        }:
            continue
        if candidates:
            matches.append(NameMatch(start, end, mention, candidates))
        elif not matches and not any(
            contains_phrase(normalize(term), mention) for term in settings.follow_up_terms
        ):
            plan.missing_mention = mention

    matches = _conversation_matches(matches, words, index, settings, history, plan)
    if not matches and not plan.response_note and any(
        contains_phrase(normalized, normalize(term))
        for term in settings.follow_up_terms
        if normalize(term)
    ):
        previous = next((turn.content for turn in reversed(history) if turn.role == "user"), "")
        prior = _rule_name_matches(previous, index, settings, fuzzy=True)
        identifiers = {
            candidate.summary.entity_id for match in prior for candidate in match.candidates
        }
        if len(identifiers) == 1:
            matches = prior

    if not plan.classified and len(matches) == 1:
        match = matches[0]
        prefix = tuple(words[:match.start])
        suffix = tuple(words[match.end:])
        if prefix in {("the", "con"), ("vay", "con"), ("con",)} and suffix in {
            (), ("thi", "sao"), ("thi", "the", "nao"),
        }:
            previous = next((turn.content for turn in reversed(history) if turn.role == "user"), "")
            plan.relation_types = _relation_types_for_question(previous, settings)
            plan.classified = bool(plan.relation_types)

    entities: dict[str, RetrievedEntity] = {}
    for match in sorted(matches, key=lambda item: item.start):
        if len(entities) >= settings.entity_limit:
            break
        picked = _choose_candidate(
            match.mention, match.candidates, selected.get(match.mention), settings.entity_limit,
        )
        if isinstance(picked, ChatClarification):
            plan.clarification = picked
            break
        entities.setdefault(picked.summary.entity_id, picked)
    plan.entities = list(entities.values())
    people_count = sum(item.summary.entity_type == "Person" for item in plan.entities)
    club_count = sum(item.summary.entity_type == "Club" for item in plan.entities)
    if not plan.classified and people_count == len(plan.entities) == 1 and len(matches) == 1:
        person = plan.entities[0].summary
        match = matches[0]
        if (
            match.start == 0
            and (not person.roles or "player" in person.roles)
            and re.fullmatch(r"(?:clb|cau lac bo|doi(?: bong)?) nao", " ".join(words[match.end:]))
        ):
            plan.relation_types = {"PLAYED_FOR", "LOANED_TO"}
    if people_count == len(plan.entities) == 2 and asks_for_shared_club(question):
        plan.classified = True
    if people_count == 2 and club_count == 1:
        if contains_phrase(normalized, "trung mua"):
            plan.compare_tenures = "overlap"
        elif contains_phrase(normalized, "cung mot nam"):
            plan.compare_tenures = "start_year"
        if plan.compare_tenures:
            plan.relation_types = {"PLAYED_FOR"}
    if plan.entities:
        plan.missing_mention = None
    plan.scope = relation_scope(question, len(plan.entities), has_relations=bool(plan.relation_types))
    plan.wants_list = bool(LIST_REQUEST.search(normalized))
    if plan.relation_types or plan.analytics_categories or (len(plan.entities) >= 2 and generic):
        plan.classified = True
    if re.search(r"\bnhieu dong doi hon\b", normalized) and len(plan.entities) >= 2:
        plan.teammate_counts = True
        plan.analytics_categories.add("relation_counts")
    if not plan.clarification:
        plan.metric_query, plan.metric_clarification = understand_metric_query(
            question, history, index, named_count=len(plan.entities),
        )
        if plan.metric_query:
            plan.analytics_categories.add(plan.metric_query.metric)
    return plan
