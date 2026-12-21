"""Gắn truy vấn có kiểu của planner vào đồ thị: phân giải tên, kiểm tra, dựng QuestionPlan.

Đây là ranh giới giữa output của LLM và code tất định. Mọi lỗi model có thể sửa được
(tên không có trong hội thoại, so sánh thiếu thực thể) ném ``SpecError`` để planner
thử lại một lần kèm thông báo lỗi. Code không tự đổi ý định mà model đã chọn.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from football_kg.api.schemas import ChatClarification, ChatRequest, ChatState, ChatTurn
from football_kg.chat import messages
from football_kg.chat.claims import make_claims
from football_kg.chat.entity_resolution import (
    EntityNameIndex,
    _rule_name_matches,
    by_prominence,
    contains_phrase,
    dominant_candidate,
    normalize,
)
from football_kg.chat.metric_queries import MetricQuery
from football_kg.chat.neo4j_repository import RetrievedEntity
from football_kg.chat.query_spec import (
    RELATION_EDGES,
    Aggregate,
    Clarify,
    Find,
    GraphStats,
    Metric,
    OutOfScope,
    Path,
    PlannerOutput,
    Profile,
    Query,
    Relations,
    SnapshotInfo,
    query_names,
)
from football_kg.chat.question_plan import (
    AggregateQuery,
    FindQuery,
    QuestionPlan,
)
from football_kg.chat.relation_scope import RelationScope
from football_kg.config import ChatRetrievalSection


NAME_ERROR = "does not appear in the question or the conversation"


class SpecError(ValueError):
    """Truy vấn của model sai theo cách model có thể tự sửa khi được báo lỗi."""


# Tên intent cũ: retrieval và bộ chấm eval vẫn đọc semantic_intent.
RELATION_INTENT = {
    "played_for": "played_for_club", "managed": "managed_club", "teammate": "teammates",
    "transferred": "transfers", "loaned": "loans", "coached": "coached_players",
    "conflict": "conflicts", "any": "relationship",
}
CONNECTION_WORDS = ("ket noi", "lien ket", "moi quan he", "degree", "bac", "pagerank", "connection")
NUMBER_WORDS = ("mot", "hai", "ba", "bon", "nam", "sau", "bay", "tam", "chin", "muoi")


@dataclass(frozen=True)
class Turn:
    """Những gì người dùng đã viết hoặc đã thấy: giới hạn tên model được phép dùng."""

    payload: ChatRequest
    history: list[ChatTurn]
    state: ChatState | None

    @property
    def question(self) -> str:
        return normalize(self.payload.message)

    @property
    def user_text(self) -> str:
        return normalize(" ".join([
            self.payload.message, *(turn.content for turn in self.history if turn.role == "user"),
        ]))

    @property
    def visible_text(self) -> str:
        shown = self.state.names() if self.state else []
        return normalize(" ".join([
            self.payload.message, *(turn.content for turn in self.history), *shown,
        ]))


def bind(
    output: PlannerOutput, turn: Turn, index: EntityNameIndex, settings: ChatRetrievalSection,
) -> QuestionPlan:
    query = canonical(output.query)
    plan = QuestionPlan(semantic_intent=query.op, classified=True)
    if isinstance(query, Relations):
        # Đặt trước khi phân giải tên: câu hỏi về tên không có trong đồ thị vẫn giữ ý định.
        plan.semantic_intent = RELATION_INTENT.get(query.relation, query.relation)
        plan.relation_types = set(RELATION_EDGES[query.relation])
    elif isinstance(query, Path):
        plan.semantic_intent = "path"
    elif isinstance(query, Aggregate):
        _reject_named_aggregate(turn, index, settings)
    if isinstance(query, (Clarify, OutOfScope, SnapshotInfo, GraphStats)):
        return _bind_without_entities(query, plan)
    if isinstance(query, Metric) and query.metric == "unspecified":
        plan.metric_clarification = "metric"
        return plan
    if isinstance(query, Metric) and query.metric == "degree" and not query.teammates_of:
        # Có teammates_of thì "đồng đội" là nhóm được xếp hạng, không phải tiêu chí đếm.
        _reject_degree_for_relation(turn, settings)

    resolved = _resolve_names(query_names(query), turn, index, settings, plan)
    if resolved is None:
        return plan
    excluded = [resolved[name] for name in getattr(query, "exclude", [])]
    plan.excluded_ids = {item.summary.entity_id for item in excluded}
    named = [resolved[name] for name in getattr(query, "entities", [])]
    plan.entities = list({item.summary.entity_id: item for item in named}.values())

    match query:
        case Relations():
            _bind_relations(query, turn, plan)
        case Path():
            if len(plan.entities) != 2:
                raise SpecError("path needs two different entities")
        case Aggregate():
            plan.aggregate = AggregateQuery(
                relation=query.relation, edge_types=_primary_edges(query.relation),
                node_type=query.node_type, descending=query.descending, limit=query.limit,
            )
        case Find():
            plan.find = FindQuery(
                node_type=query.node_type, limit=query.limit,
                conditions=tuple(
                    (condition.relation, _primary_edges(condition.relation),
                     resolved[condition.target].summary.entity_id, resolved[condition.target].summary.name)
                    for condition in query.conditions
                ),
            )
        case Metric():
            _bind_metric(query, turn, index, settings, plan, resolved)
        case Profile():
            plan.profile_facts = tuple(dict.fromkeys(query.facts))
    return plan


def ask_for_entity(output: PlannerOutput) -> QuestionPlan:
    """Model hiểu yêu cầu nhưng không chỉ ra được người/CLB nào: giữ ý định, hỏi lại tên."""
    query = canonical(output.query)
    plan = QuestionPlan(response_note=messages.ASK_ENTITY_NAME, semantic_intent=query.op, classified=True)
    if isinstance(query, Relations):
        plan.semantic_intent = RELATION_INTENT.get(query.relation, query.relation)
        plan.relation_types = set(RELATION_EDGES[query.relation])
    return plan


def canonical(query: Query) -> Query:
    """Một ý nghĩa, một cách thực thi: gộp các truy vấn tương đương về dạng có sẵn bằng chứng."""
    if isinstance(query, Find) and len(query.conditions) == 1:
        # "Ai từng chơi cho Juventus" = các cầu thủ nối với Juventus.
        condition = query.conditions[0]
        return Relations(op="relations", entities=[condition.target], relation=condition.relation)
    if (
        isinstance(query, Find) and query.node_type == "Club" and len(query.conditions) == 2
        and all(condition.relation in {"played_for", "any"} for condition in query.conditions)
    ):
        # "CLB nào có cả A lẫn B" = CLB chung của hai người.
        return Relations(
            op="relations", entities=[condition.target for condition in query.conditions],
            relation="played_for", shared=True,
        )
    return query


def _reject_named_aggregate(turn: Turn, index: EntityNameIndex, settings: ChatRetrievalSection) -> None:
    named = [
        match.mention
        for match in _rule_name_matches(turn.payload.message, index, settings, fuzzy=False)
        if match.candidates
    ]
    if named:
        raise SpecError(
            f"the question names {named[0]}; aggregate ranks the whole graph. To count the "
            "relationships of a named person or club use op=relations with answer=how_many"
        )


def asked_relations(text: str, settings: ChatRetrievalSection) -> list[str]:
    """Quan hệ mà câu viết ra bằng từ trong ``relation_intents`` (cùng bảng với phần nhận diện tên)."""
    normalized = normalize(text)
    found = [
        relation for relation, intent in RELATION_INTENT.items()
        if intent in settings.relation_intents
        and any(contains_phrase(normalized, normalize(term)) for term in settings.relation_intents[intent].terms)
    ]
    # "cho mượn" là một kiểu chuyển nhượng: câu nói cho mượn không đồng thời hỏi chuyển nhượng.
    return [item for item in found if not (item == "transferred" and "loaned" in found)]


def _reject_degree_for_relation(turn: Turn, settings: ChatRetrievalSection) -> None:
    question = turn.question
    if any(contains_phrase(question, word) for word in CONNECTION_WORDS):
        return
    relations = asked_relations(question, settings)
    if relations:
        raise SpecError(
            f"the question counts '{relations[0]}' relationships, not connections; degree counts "
            f"every edge. Use op=aggregate relation={relations[0]} to rank the graph, or "
            f"op=relations relation={relations[0]} answer=how_many for named people or clubs"
        )


def _bind_without_entities(query: Query, plan: QuestionPlan) -> QuestionPlan:
    match query:
        case Clarify(reason="missing_metric"):
            plan.metric_clarification = "metric"
        case Clarify():
            plan.response_note = {
                "missing_entity": messages.ASK_ENTITY_NAME,
                "ambiguous_person": messages.ASK_WHICH_PERSON,
                "ambiguous_club": messages.ASK_WHICH_CLUB,
            }[query.reason]
        case OutOfScope():
            plan.response_note = {
                "match_stats": messages.NO_MATCH_STATISTICS,
                "not_stored": messages.NOT_STORED,
                "greeting": messages.GREETING,
                "opinion": messages.NO_OPINIONS,
                "off_topic": messages.OFF_TOPIC,
            }[query.reason]
        case SnapshotInfo():
            plan.snapshot_date_requested = True
        case GraphStats():
            plan.analytics_categories = {query.topic}
    return plan


def _primary_edges(relation: str) -> tuple[str, ...]:
    edges = RELATION_EDGES[relation]
    return edges[:1]


def _bind_relations(query: Relations, turn: Turn, plan: QuestionPlan) -> None:
    if query.answer == "check" or (
        query.answer in {"when", "which"} and not (query.shared or query.compare_tenures)
    ):
        # check: mệnh đề người dùng hỏi / khẳng định. Câu "năm nào" / "ai ở Y" về một người và một
        # CLB ngầm định người đó từng ở CLB đó; câu đếm thì CLB có thể chỉ là đối thủ ("trước khi
        # đối đầu Real"). Không thành mệnh đề: trả lời như thường.
        plan.claims = make_claims(
            query.relation,
            [item.summary for item in plan.entities if item.summary.entity_id not in plan.excluded_ids],
            turn.payload.message, presupposed=query.answer != "check", shared=query.shared,
        )
    if query.answer == "how_many" and query.relation == "teammate":
        plan.teammate_counts = True
        return
    if query.answer == "how_many":
        # Đếm trên chính danh sách có dẫn chứng: câu trả lời giữ tên và nguồn, nên planner nhầm
        # "những CLB nào", "có ... không", "năm nào" thành câu đếm cũng không làm mất thông tin
        # hay quan hệ giữa hai thực thể được nêu tên.
        plan.count_relation = query.relation
    if query.shared and len(plan.entities) == 2 and query.relation in {"played_for", "any"}:
        plan.semantic_intent = "shared_club"
    if query.compare_tenures:
        plan.compare_tenures = query.compare_tenures
        plan.relation_types = {"PLAYED_FOR"}
    years, plan.seasons = _confirmed_dates(query, turn.user_text)
    plan.wants_list = query.answer in {"which", "how_many"} and query.relation != "any"
    plan.scope = RelationScope(
        years=years,
        country=(),
        result_limit=_confirmed_limit(query.limit, turn.user_text),
        shared=len(plan.entities) == 2 and (query.shared or plan.semantic_intent == "shared_club"),
        needs_neighbors=bool(
            query.compare_tenures or query.relation in {"loaned", "transferred"}
            or (query.answer == "how_many" and len(plan.entities) == 2)
        ),
        time_question=query.answer == "when" or query.compare_tenures is not None,
    )


def _bind_metric(
    query: Metric, turn: Turn, index: EntityNameIndex, settings: ChatRetrievalSection,
    plan: QuestionPlan, resolved: dict[str, RetrievedEntity],
) -> None:
    metric = query.metric
    plan.analytics_categories = {metric}
    if query.mode in {"value", "compare"}:
        if not plan.entities:
            raise SpecError(f"metric mode={query.mode} needs the named entities")
        if query.mode == "compare" and len(plan.entities) < 2:
            raise SpecError(
                "metric mode=compare needs two different people or clubs; keep every entity "
                "the user is comparing, including the one from the previous turn"
            )
        plan.metric_comparison = metric
        return
    if query.mode == "exact" and query.exact_degree is None:
        raise SpecError("metric mode=exact needs exact_degree")
    displayed: tuple[str, ...] = ()
    if query.mode == "reverse_previous":
        displayed = _previous_ranking(turn, index, settings)
        if not displayed:
            plan.metric_clarification = "list"
            return
    teammates_of = resolved[query.teammates_of].summary.entity_id if query.teammates_of else None
    exact = query.exact_degree if query.mode == "exact" else None
    plan.metric_query = MetricQuery(
        "degree" if exact is not None else metric,
        descending=query.descending,
        limit=len(displayed) or (100 if exact is not None else query.limit),
        exact_degree=exact,
        entity_type=None if query.node_type == "all" else query.node_type,
        players_only=query.players_only,
        teammates_of=teammates_of,
        displayed_ids=tuple(reversed(displayed)),
    )


def _previous_ranking(
    turn: Turn, index: EntityNameIndex, settings: ChatRetrievalSection,
) -> tuple[str, ...]:
    if turn.state and turn.state.results:
        return tuple(item.entity_id for item in turn.state.results)
    prior = next((item.content for item in reversed(turn.history) if item.role == "assistant"), "")
    items = re.split(r"(?:^|\s)\d{1,2}[.)]\s+|^\s*[-*]\s+", prior, flags=re.M)[1:]
    shown = []
    for item in items:
        matches = _rule_name_matches(item, index, settings, fuzzy=False)
        if len(matches) != 1 or len(matches[0].candidates) != 1:
            return ()
        shown.append(matches[0].candidates[0].summary.entity_id)
    return tuple(shown) if 2 <= len(set(shown)) == len(shown) <= 20 else ()


def _confirmed_dates(
    query: Relations, user_text: str,
) -> tuple[tuple[int | None, int | None] | None, tuple[str, ...]]:
    """Năm và mùa chỉ được giữ khi người dùng đã viết năm đó (model hay chép từ câu trả lời)."""
    written = {int(year) for year in re.findall(r"\b(?:18|19|20)\d{2}\b", user_text)}
    start, end = (
        year if year is not None and written & {year - 1, year, year + 1} else None
        for year in (query.start_year, query.end_year)
    )
    if start and end and start > end:
        start = end = None
    seasons = tuple(season for season in query.seasons if written & {int(season[:4]), int(season[:4]) + 1})
    return ((start, end) if start or end else None), seasons


def _confirmed_limit(limit: int | None, user_text: str) -> int | None:
    if limit is None:
        return None
    labels = [str(limit)] + ([NUMBER_WORDS[limit - 1]] if limit <= len(NUMBER_WORDS) else [])
    return limit if any(contains_phrase(user_text, label) for label in labels) else None


def _resolve_names(
    names: list[str], turn: Turn, index: EntityNameIndex, settings: ChatRetrievalSection,
    plan: QuestionPlan,
) -> dict[str, RetrievedEntity] | None:
    """Tên → thực thể. Trả None khi phải dừng (không tìm thấy, cần hỏi lại)."""
    selected = {normalize(item.mention): item.entity_id for item in turn.payload.entity_selections}
    earlier = normalize(" ".join(item.content for item in turn.history))
    state_ids = {normalize(name): entity_id for name, entity_id in (turn.state.name_ids() if turn.state else [])}
    resolved: dict[str, RetrievedEntity] = {}
    for raw in names:
        mention = normalize(raw)
        if mention in state_ids and (entity := index.by_id.get(state_ids[mention])):
            resolved[raw] = entity
            continue
        span = (
            _written_span(mention, turn.visible_text, settings)
            or _misspelled_span(mention, turn.visible_text, index, settings)
        )
        if not span:
            raise SpecError(
                f"'{raw}' {NAME_ERROR}. Use only names the user wrote; if the person or club is "
                "not named anywhere, use op=clarify with reason=missing_entity"
            )
        candidates = (
            index.exact_names(span, settings.entity_aliases, allow_fragments=True)
            or index.close_names(span)
            or _contained_name(span, index, settings)
        )
        if not candidates:
            plan.missing_mention = raw
            return None
        shown = by_prominence(candidates)[:settings.entity_limit]
        chosen = next((item for item in shown if item.summary.entity_id == selected.get(span)), None)
        if chosen is None and len(candidates) > 1:
            chosen = _spelled_out(span, candidates, turn.payload.message, index, settings)
        if chosen is None and len(candidates) > 1:
            # "Quay lại Ronaldo": hội thoại đã gọi đúng một ứng viên bằng tên đầy đủ.
            named = [item for item in candidates if contains_phrase(earlier, normalize(item.summary.name))]
            chosen = named[0] if len(named) == 1 else dominant_candidate(candidates)
        if chosen is None and len(candidates) > 1:
            plan.clarification = ChatClarification(mention=span, choices=[item.summary for item in shown])
            return None
        resolved[raw] = chosen or shown[0]
    return resolved


def _contained_name(
    span: str, index: EntityNameIndex, settings: ChatRetrievalSection,
) -> tuple[RetrievedEntity, ...]:
    """Tên model viết kèm mô tả ("Ronaldo người Bồ Đào Nha"): lấy đúng một tên đồ thị nằm trong đó."""
    matches = _rule_name_matches(span, index, settings, fuzzy=False)
    return matches[0].candidates if len(matches) == 1 else ()


def _written_span(mention: str, text: str, settings: ChatRetrievalSection) -> str | None:
    """Phần dài nhất của tên model trả về mà hội thoại thật sự có ("Mohamed Salah" → "salah")."""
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


def _misspelled_span(
    mention: str, text: str, index: EntityNameIndex, settings: ChatRetrievalSection,
) -> str | None:
    """Model sửa lỗi gõ ("arsernal" → "Arsenal"): nhận khi đúng một đoạn người dùng viết trỏ tới cùng thực thể."""
    meant = {item.summary.entity_id for item in index.exact_names(mention, settings.entity_aliases, allow_fragments=True)}
    spans = {
        match.mention
        for match in _rule_name_matches(text, index, settings, fuzzy=True)
        if meant & {item.summary.entity_id for item in match.candidates}
    }
    return spans.pop() if len(spans) == 1 else None


def _spelled_out(
    mention: str, candidates: tuple[RetrievedEntity, ...], question: str,
    index: EntityNameIndex, settings: ChatRetrievalSection,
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
