"""Registry intent → handler cho chatbot.

``ChatService.answer()`` lập ``QuestionPlan`` rồi giao cho handler đầu tiên trong
``HANDLERS`` có ``matches(plan)`` đúng. Thứ tự trong ``HANDLERS`` là tường minh và
có ý nghĩa: các câu trả lời tất định (chỉ số, ngày snapshot, đếm đồng đội) đứng
trước, sau đó là hỏi lại, cuối cùng là truy xuất đồ thị + LLM.

Thêm intent mới: viết một class có ``name``, ``matches`` và ``handle``, rồi chèn
vào ``HANDLERS`` đúng vị trí. ``handle`` trả ``None`` nếu muốn nhường cho handler
kế tiếp.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Any, Protocol

from football_kg.api.schemas import (
    ChatCitation, ChatRequest, ChatResponse, ChatState, ChatStateEntity, ChatTurn, EntitySummary,
)
from football_kg.chat import messages
from football_kg.chat.errors import ChatProviderError
from football_kg.chat.grounding import finalize_grounding, numbers_outside_snapshot
from football_kg.chat.metric_queries import MetricQuery
from football_kg.chat.neo4j_repository import Neo4jChatRepository
from football_kg.chat.retrieval import GroundedContext, retrieve_graph_context
from football_kg.chat.question_plan import FindQuery, QuestionPlan
from football_kg.chat.relation_scope import RelationScope
from football_kg.config import ChatSettings


Generate = Callable[[str, str, int], str]


@dataclass
class ChatContext:
    payload: ChatRequest
    plan: QuestionPlan
    repo: Neo4jChatRepository
    history: list[ChatTurn]
    settings: ChatSettings
    provider: str
    model: str
    system_prompt: str
    generate: Generate

    def respond(
        self, answer: str, *, grounded: bool, results: Sequence[tuple[str, str]] = (), **fields: Any,
    ) -> ChatResponse:
        """``results``: (entity_id, name) đã hiển thị theo thứ tự, để lượt sau trỏ tới "đội thứ hai"."""
        return ChatResponse(
            answer=answer,
            snapshot_id=self.repo.snapshot_id,
            provider=self.provider,
            model=self.model,
            grounded=grounded,
            state=ChatState(results=[
                ChatStateEntity(entity_id=entity_id, name=name) for entity_id, name in results[:20]
            ]),
            **fields,
        )


class IntentHandler(Protocol):
    name: str

    def matches(self, plan: QuestionPlan) -> bool: ...

    def handle(self, ctx: ChatContext) -> ChatResponse | None: ...


class MetricComparisonHandler:
    """So sánh PageRank / bậc giữa các thực thể được nêu tên."""

    name = "metric_comparison"

    def matches(self, plan: QuestionPlan) -> bool:
        return plan.metric_comparison is not None

    def handle(self, ctx: ChatContext) -> ChatResponse:
        metric = ctx.plan.metric_comparison
        entities = ctx.plan.entities
        label = messages.metric_label(metric)
        values = [item.metrics.get(metric) for item in entities]
        missing = [item.summary.name for item, value in zip(entities, values) if value is None]
        if missing:
            answer = messages.metric_missing(label, missing)
        elif len(entities) == 1:
            answer = messages.metric_value(entities[0].summary.name, label, values[0])
        else:
            highest = max(values)
            leaders = [item.summary.name for item, value in zip(entities, values) if value == highest]
            names = " và ".join(leaders)
            if len(leaders) == len(entities):
                answer = (
                    messages.pagerank_floor_tie(names, highest)
                    if metric == "pagerank" and _is_pagerank_floor(ctx, highest)
                    else messages.metric_tie(names, label, highest)
                )
            else:
                verb = "cao hơn" if len(entities) == 2 else "cao nhất trong nhóm"
                rows = "\n".join(
                    f"- {item.summary.name}: {value}" for item, value in zip(entities, values)
                )
                answer = messages.metric_leader(names, label, verb, rows)
        return ctx.respond(
            answer,
            grounded=not missing,
            grounding_status="insufficient_evidence" if missing else "fully_grounded",
            reasoning_type="none" if missing else "network_analysis",
            entities=[item.summary for item in entities],
        )


def _is_pagerank_floor(ctx: ChatContext, value: float) -> bool:
    """True khi ``value`` là PageRank thấp nhất snapshot, mức mà rất nhiều nút cùng có."""
    lowest = ctx.repo.metric_results(MetricQuery(metric="pagerank", descending=False, limit=1))
    return bool(lowest) and lowest[0]["value"] == value


class MetricRankingHandler:
    """Xếp hạng theo PageRank / bậc, hoặc tra bậc chính xác."""

    name = "metric_ranking"

    def matches(self, plan: QuestionPlan) -> bool:
        return plan.metric_query is not None

    def handle(self, ctx: ChatContext) -> ChatResponse:
        query = ctx.plan.metric_query
        rows = ctx.repo.metric_results(query)
        if query.displayed_ids:
            by_id = {str(row["entity_id"]): row for row in rows}
            rows = (
                [by_id[identifier] for identifier in query.displayed_ids]
                if all(identifier in by_id for identifier in query.displayed_ids)
                else []
            )
        lines = [
            messages.metric_row(index, row["name"], query.metric, row["value"])
            for index, row in enumerate(rows[:query.limit], 1)
        ]
        if len(rows) > query.limit:
            lines.append(messages.metric_truncated(query.limit))
        return ctx.respond(
            "\n".join(lines) if lines else messages.NO_METRIC_MATCH,
            grounded=bool(rows),
            results=[(str(row["entity_id"]), row["name"]) for row in rows[:query.limit]],
            grounding_status="fully_grounded" if rows else "insufficient_evidence",
            reasoning_type="network_analysis" if rows else "none",
        )


class SnapshotDateHandler:
    """Dữ liệu cập nhật đến khi nào."""

    name = "snapshot_date"

    def matches(self, plan: QuestionPlan) -> bool:
        return plan.snapshot_date_requested

    def handle(self, ctx: ChatContext) -> ChatResponse:
        raw_date = str(ctx.repo.snapshot_created_at or "")[:10]
        try:
            created = date.fromisoformat(raw_date).strftime("%d/%m/%Y")
        except ValueError:
            created = None
        return ctx.respond(
            messages.snapshot_date(created),
            grounded=created is not None,
            grounding_status="partially_grounded" if created else "insufficient_evidence",
            entities=[item.summary for item in ctx.plan.entities],
        )


class TeammateCountHandler:
    """Đếm số đồng đội của từng cầu thủ, hoặc trên toàn đồ thị."""

    name = "teammate_count"

    def matches(self, plan: QuestionPlan) -> bool:
        return plan.teammate_counts and not (plan.clarification or plan.missing_mention)

    def handle(self, ctx: ChatContext) -> ChatResponse | None:
        entities = [item.summary for item in ctx.plan.entities]
        rows = ctx.repo.teammate_counts([entity.entity_id for entity in entities])
        if entities:
            answer = "\n".join(messages.teammate_total(row["name"], row["total"]) for row in rows)
        else:
            answer = messages.teammate_people(len(rows))
        if not answer:
            return None  # Không có số liệu: để handler sau xử lý.
        return ctx.respond(
            answer,
            grounded=True,
            grounding_status="fully_grounded",
            reasoning_type="network_analysis",
            entities=entities,
        )


class AggregateHandler:
    """Xếp hạng toàn đồ thị theo số thực thể nối qua một loại quan hệ."""

    name = "aggregate"

    def matches(self, plan: QuestionPlan) -> bool:
        return plan.aggregate is not None

    def handle(self, ctx: ChatContext) -> ChatResponse:
        query = ctx.plan.aggregate
        rows = ctx.repo.relation_totals(query)
        if rows:
            answer = "\n".join([
                messages.aggregate_heading(query.relation, query.node_type, query.descending),
                *(messages.aggregate_row(index, row["name"], row["total"]) for index, row in enumerate(rows, 1)),
            ])
        else:
            answer = messages.NO_AGGREGATE_MATCH
        return ctx.respond(
            answer or messages.NO_AGGREGATE_MATCH,
            grounded=bool(rows),
            results=[(row["entity_id"], row["name"]) for row in rows],
            grounding_status="fully_grounded" if rows else "insufficient_evidence",
            reasoning_type="network_analysis" if rows else "none",
            entities=[item.summary for item in ctx.plan.entities],
        )


class FindHandler:
    """Thực thể thỏa mọi điều kiện quan hệ."""

    name = "find"

    def matches(self, plan: QuestionPlan) -> bool:
        return plan.find is not None

    def handle(self, ctx: ChatContext) -> ChatResponse:
        query = ctx.plan.find
        rows = ctx.repo.entities_matching_all(query)
        conditions = [
            messages.FIND_CONDITION[relation].format(target) for relation, _, _, target in query.conditions
        ]
        if not rows:
            return ctx.respond(
                messages.find_empty(conditions), grounded=False,
                grounding_status="insufficient_evidence", reasoning_type="none",
            )
        grounded = self._evidence(ctx, query, rows)
        cited = [row for row in rows if row["entity_id"] in grounded.target_citations]
        shown = cited or rows
        names = [
            f"{row['name']} [{', '.join(map(str, grounded.target_citations[row['entity_id']]))}]"
            if cited else row["name"]
            for row in shown
        ]
        answer = f"{messages.find_heading(conditions)} {', '.join(names)}."
        if cited and len(cited) < len(rows):
            answer += " " + messages.find_uncited(len(rows) - len(cited))
        if len(rows) == query.limit:
            answer += f" (hiển thị {query.limit} kết quả đầu, xếp theo PageRank)"
        return ctx.respond(
            answer,
            grounded=True,
            results=[(row["entity_id"], row["name"]) for row in shown],
            grounding_status="fully_grounded" if cited else "partially_grounded",
            reasoning_type="direct",
            entities=grounded.entities,
            citations=grounded.citations if cited else [],
        )

    @staticmethod
    def _evidence(ctx: ChatContext, query: FindQuery, rows: list[dict[str, Any]]) -> GroundedContext:
        """Dẫn chứng cho tập kết quả đã biết: cạnh có nguồn giữa mỗi kết quả và mọi đích."""
        index = ctx.repo.entity_name_index.by_id
        plan = QuestionPlan(
            entities=[index[target_id] for _, _, target_id, _ in query.conditions],
            relation_types={edge for _, edges, _, _ in query.conditions for edge in edges},
            scope=RelationScope(
                years=None, country=(), result_limit=None, shared=True,
                needs_neighbors=False, time_question=False,
            ),
            allowed_neighbors=tuple(row["entity_id"] for row in rows),
            semantic_intent="find",
        )
        settings = ctx.settings.retrieval.model_copy(
            update={"max_edges": len(rows) * len(query.conditions)},
        )
        return retrieve_graph_context(ctx.payload.message, ctx.repo, settings, plan=plan)


class ClarificationHandler:
    """Hỏi lại người dùng hoặc trả lời ngoài phạm vi, không truy xuất đồ thị."""

    name = "clarification"

    def matches(self, plan: QuestionPlan) -> bool:
        return bool(
            plan.response_note
            or plan.clarification
            or plan.metric_clarification
            or plan.missing_mention
            or not (plan.entities or plan.analytics_categories)
        )

    def handle(self, ctx: ChatContext) -> ChatResponse:
        plan = ctx.plan
        if plan.clarification:
            answer = messages.ask_which_entity([item.name for item in plan.clarification.choices])
        elif plan.metric_clarification:
            answer = messages.METRIC_CLARIFICATIONS[plan.metric_clarification]
        elif plan.missing_mention:
            answer = messages.missing_mention(plan.missing_mention)
        elif plan.response_note:
            answer = plan.response_note
        else:
            answer = messages.ASK_ENTITY_NAME
        return ctx.respond(answer, grounded=False, clarification=plan.clarification)


class CountComparisonHandler:
    """"A và B ai ... nhiều hơn": truy xuất và đếm riêng từng người, rồi mới so.

    Truy xuất gộp hai người dùng chung hạn mức dẫn chứng (người sau có thể bị cắt hết) và gán
    chung nguồn khi hai người cùng tới một CLB, nên mỗi người được đếm như câu hỏi một người.
    """

    name = "count_comparison"

    def matches(self, plan: QuestionPlan) -> bool:
        shared = plan.scope is not None and plan.scope.shared
        # Bộ lọc cạnh chung chưa áp mùa giải: câu có mùa để writer đọc mùa trên từng cạnh.
        return bool(plan.count_relation) and len(plan.entities) == 2 and not shared and not plan.seasons

    def handle(self, ctx: ChatContext) -> ChatResponse:
        settings = ctx.settings.retrieval
        rows: list[messages.ComparedCount] = []
        citations: list[ChatCitation] = []
        entities: list[EntitySummary] = []
        # Đếm trên toàn bộ danh sách: giới hạn hiển thị ("chỉ hiện 1 CLB") không được làm đổi tổng.
        scope = replace(ctx.plan.scope, result_limit=None) if ctx.plan.scope else None
        for entity in ctx.plan.entities:
            grounded = retrieve_graph_context(
                ctx.payload.message, ctx.repo, settings, plan=replace(ctx.plan, entities=[entity], scope=scope),
            )
            renumber = {item.index: item.index + len(citations) for item in grounded.citations}
            citations += [item.model_copy(update={"index": renumber[item.index]}) for item in grounded.citations]
            entities += [item for item in grounded.entities if item not in entities]
            items = [
                f"{target.name} [{', '.join(str(renumber[number]) for number in numbers)}]"
                for target in grounded.listed_targets
                if (numbers := grounded.target_citations.get(target.entity_id))
            ]
            capped = len(grounded.citations) >= settings.max_citations or grounded.fact_count >= settings.max_edges
            rows.append(messages.ComparedCount(entity.summary.name, entity.summary.entity_type, items, capped))
        answer = messages.count_comparison(ctx.plan.count_relation, rows)
        cited = any(row.items for row in rows)
        return ctx.respond(
            answer,
            grounded=cited,
            grounding_status="fully_grounded" if cited else "insufficient_evidence",
            reasoning_type="direct" if cited else "none",
            entities=entities,
            citations=citations if cited else [],
        )


class GraphRagHandler:
    """Truy xuất đồ thị, để LLM diễn đạt, rồi kiểm tra citation."""

    name = "graph_rag"

    def matches(self, plan: QuestionPlan) -> bool:
        return True

    def handle(self, ctx: ChatContext) -> ChatResponse:
        plan = ctx.plan
        generation = ctx.settings.generation
        grounded = retrieve_graph_context(
            ctx.payload.message, ctx.repo, ctx.settings.retrieval, plan=plan,
        )
        if grounded.verified_answer:
            answer = grounded.verified_answer
        elif plan.history_source and grounded.fact_count and grounded.citations:
            answer = messages.history_source(*plan.history_source)
        elif grounded.analytics_answer:
            answer = grounded.analytics_answer
        elif not (grounded.fact_count or grounded.analytics_fact_count):
            if plan.scope and plan.scope.country:
                return ctx.respond(
                    messages.NO_CLUB_COUNTRY_EVIDENCE,
                    grounded=False,
                    entities=grounded.entities,
                )
            answer = generation.insufficient_evidence_message
        elif grounded.fallback_answer and grounded.listed_targets and (
            plan.wants_list or (plan.scope and (plan.scope.result_limit or plan.scope.country))
        ):
            # Danh sách lấy thẳng từ đồ thị: model nhỏ hay thêm năm không có trong dữ liệu.
            answer = grounded.fallback_answer
            if plan.count_relation and len(plan.entities) == 1:
                subject = plan.entities[0].summary
                total = len(grounded.listed_targets)
                count = messages.entity_count(subject.name, plan.count_relation, subject.entity_type, total)
                answer = "\n".join([count, answer])
        else:
            request = self._generation_input(ctx, grounded)
            try:
                answer = ctx.generate(ctx.system_prompt, request, generation.max_tokens)
                if wrong := numbers_outside_snapshot(answer, grounded, ctx.payload.message):
                    # Như planner: báo đúng lỗi cho model sửa một lần thay vì bỏ cả câu trả lời.
                    answer = ctx.generate(
                        ctx.system_prompt,
                        f"{request}\n\nYOUR PREVIOUS ANSWER (rejected):\n{answer}\n\n"
                        f"It used numbers that are not in GRAPH CONTEXT: {', '.join(wrong)}. "
                        "Rewrite the answer using only numbers copied from GRAPH CONTEXT; do not "
                        "compute percentages, ratios or other new numbers.",
                        generation.max_tokens,
                    )
            except ChatProviderError:
                if not grounded.fallback_answer:
                    raise
                answer = grounded.fallback_answer

        result = finalize_grounding(
            answer, grounded, question=ctx.payload.message,
            insufficient_message=generation.insufficient_evidence_message,
        )
        return ctx.respond(
            result.answer,
            grounded=result.grounded,
            results=[(item.entity_id, item.name) for item in grounded.listed_targets],
            grounding_status=result.status,
            reasoning_type=grounded.reasoning_type,
            hops=min((path.hops for path in grounded.paths), default=0),
            entities=grounded.entities,
            # Câu "không đủ dữ liệu" không dựa vào nguồn nào, nên không kèm nguồn.
            citations=grounded.citations if result.status != "insufficient_evidence" else [],
            paths=grounded.paths,
            network_insights=grounded.network_insights,
        )

    @staticmethod
    def _generation_input(ctx: ChatContext, grounded: GroundedContext) -> str:
        history = "\n".join(f"{turn.role.upper()}: {turn.content}" for turn in ctx.history)
        return (
            f"CONVERSATION HISTORY:\n{history or '(empty)'}\n\n"
            f"RESPONSE LANGUAGE:\n{ctx.settings.generation.response_language}\n\n"
            f"LATEST QUESTION:\n{ctx.payload.message}\n\n"
            f"GRAPH CONTEXT:\n{grounded.text}"
        )


# Thứ tự có ý nghĩa: handler đầu tiên khớp sẽ xử lý.
HANDLERS: Sequence[IntentHandler] = (
    MetricComparisonHandler(),
    MetricRankingHandler(),
    SnapshotDateHandler(),
    TeammateCountHandler(),
    AggregateHandler(),
    FindHandler(),
    ClarificationHandler(),
    CountComparisonHandler(),
    GraphRagHandler(),
)


def dispatch(ctx: ChatContext, handlers: Sequence[IntentHandler] = HANDLERS) -> ChatResponse:
    for handler in handlers:
        if handler.matches(ctx.plan) and (response := handler.handle(ctx)) is not None:
            return response
    raise RuntimeError("Không có handler nào xử lý được kế hoạch câu hỏi")
