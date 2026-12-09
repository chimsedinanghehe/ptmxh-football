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

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol

from football_kg.api.schemas import ChatRequest, ChatResponse, ChatTurn
from football_kg.chat import messages
from football_kg.chat.errors import ChatProviderError
from football_kg.chat.entity_resolution import normalize
from football_kg.chat.grounding import finalize_grounding
from football_kg.chat.global_search import GlobalSearchHandler
from football_kg.chat.metric_queries import MetricQuery
from football_kg.chat.neo4j_repository import Neo4jChatRepository
from football_kg.chat.retrieval import GroundedContext, retrieve_graph_context
from football_kg.chat.understanding import QuestionPlan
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

    def respond(self, answer: str, *, grounded: bool, **fields: Any) -> ChatResponse:
        return ChatResponse(
            answer=answer,
            snapshot_id=self.repo.snapshot_id,
            provider=self.provider,
            model=self.model,
            grounded=grounded,
            **fields,
        )


class IntentHandler(Protocol):
    name: str

    def matches(self, plan: QuestionPlan) -> bool: ...

    def handle(self, ctx: ChatContext) -> ChatResponse | None: ...


class GlobalCommunityHandler:
    """Các phép tổng hợp cộng đồng phải được Neo4j tính, không giao cho LLM ước lượng."""

    name = "global_community"

    @staticmethod
    def _kind(question: str) -> str | None:
        text = normalize(question)
        if not re.search(r"\b(?:cong dong|community|nhom)\b", text):
            return None
        patterns = (
            ("transfer", r"\b(?:chuyen nhuong|transferred to)\b.*\bnhieu nhat\b"),
            ("density", r"\bmat do\b.*\b(?:cao nhat|lon nhat)\b"),
            ("core", r"\bhat nhan\b.*\b(?:manh nhat|cao nhat|lon nhat)\b"),
            ("singletons", r"\b(?:chi gom|chi co|gom)\s+(?:1|mot)\s+(?:node|nut|thuc the)\b"),
            ("compare", r"\bso sanh\b.*\b(?:3|ba)\b.*\b(?:lon nhat|lon)\b"),
            ("dominant_relations", r"\bquan he\b.*\b(?:chu dao|pho bien|nhieu nhat)\b"),
            ("large_sparse", r"\bnhieu canh\b.*\bmat do thap\b"),
        )
        return next((kind for kind, pattern in patterns if re.search(pattern, text)), None)

    def matches(self, plan: QuestionPlan) -> bool:
        return True

    def handle(self, ctx: ChatContext) -> ChatResponse | None:
        kind = self._kind(ctx.payload.message)
        if kind is None:
            return None
        rows = ctx.repo.community_statistics()
        if not rows:
            return ctx.respond("Snapshot chưa có thống kê cộng đồng.", grounded=False)

        selected: list[dict[str, Any]]
        if kind == "density":
            selected = sorted(
                (row for row in rows if row["node_count"] > 1),
                key=lambda row: (-row["density"], -row["node_count"], row["community_id"]),
            )[:5]
            heading = "Các cộng đồng có mật độ nội bộ cao nhất"
        elif kind == "core":
            selected = sorted(
                rows,
                key=lambda row: (
                    -row["max_core_number"], -row["nucleus_size"], -row["node_count"]
                ),
            )[:5]
            heading = "Các cộng đồng có hạt nhân k-core mạnh nhất"
        elif kind == "singletons":
            count = sum(row["node_count"] == 1 for row in rows)
            return ctx.respond(
                f"Có **{count}** cộng đồng chỉ gồm một node, trên tổng số **{len(rows)}** cộng đồng.",
                grounded=True,
                grounding_status="fully_grounded",
                reasoning_type="network_analysis",
                search_mode="global",
                network_insights=[f"singleton_communities={count}", f"community_count={len(rows)}"],
            )
        elif kind == "transfer":
            selected = sorted(
                rows,
                key=lambda row: (
                    -dict(row["relation_counts"]).get("TRANSFERRED_TO", 0),
                    -row["node_count"],
                ),
            )[:5]
            heading = "Các cộng đồng có nhiều cạnh TRANSFERRED_TO nhất"
        elif kind == "large_sparse":
            densities = sorted(row["density"] for row in rows if row["node_count"] > 1)
            median = densities[len(densities) // 2] if densities else 0.0
            selected = sorted(
                (row for row in rows if row["density"] <= median),
                key=lambda row: (-row["edge_count"], row["density"]),
            )[:5]
            heading = "Cộng đồng nhiều cạnh nhưng có mật độ dưới trung vị"
        else:
            selected = sorted(rows, key=lambda row: (-row["node_count"], row["community_id"]))[:3 if kind == "compare" else 5]
            heading = (
                "So sánh ba cộng đồng lớn nhất"
                if kind == "compare"
                else "Quan hệ chủ đạo trong các cộng đồng lớn"
            )

        rendered = []
        insights = []
        for index, row in enumerate(selected, 1):
            relations = dict(row["relation_counts"])
            dominant = next(iter(row["relation_counts"]), ("không có", 0))
            transfer_count = relations.get("TRANSFERRED_TO", 0)
            extra = (
                f", TRANSFERRED_TO={transfer_count}"
                if kind == "transfer"
                else f", quan hệ chủ đạo={dominant[0]} ({dominant[1]})"
            )
            rendered.append(
                f"{index}. **{row['community_id']}**: {row['node_count']} node, "
                f"{row['edge_count']} cạnh, mật độ={row['density']:.5f}, "
                f"hạt nhân k={row['max_core_number']} ({row['nucleus_size']} node){extra}."
            )
            insights.append(
                f"{row['community_id']}: nodes={row['node_count']}, edges={row['edge_count']}, "
                f"density={row['density']:.5f}, core={row['max_core_number']}"
            )
        return ctx.respond(
            f"**{heading}:**\n" + "\n".join(rendered),
            grounded=True,
            grounding_status="fully_grounded",
            reasoning_type="network_analysis",
            search_mode="global",
            network_insights=insights,
        )


class RelationRankingHandler:
    """Xếp hạng CLB theo đúng loại cạnh, không đánh tráo thành degree tổng."""

    name = "relation_ranking"
    _relations = (
        ("TRANSFERRED_TO", ("chuyen nhuong", "chuyen den"), "nhận chuyển nhượng"),
        ("LOANED_TO", ("cho muon", "muon cau thu"), "nhận cầu thủ cho mượn"),
        ("PLAYED_FOR", ("thi dau", "choi cho", "played for"), "được ghi nhận PLAYED_FOR"),
    )

    @classmethod
    def _intent(cls, question: str) -> tuple[str, str] | None:
        text = normalize(question)
        club = re.search(r"\b(?:clb|cau lac bo|doi bong|club)\b", text)
        ranking = re.search(r"\b(?:nhieu nhat|top|xep hang|lon nhat)\b", text)
        if not (club and ranking):
            return None
        return next(
            (
                (relation_type, label)
                for relation_type, terms, label in cls._relations
                if any(term in text for term in terms)
            ),
            None,
        )

    def matches(self, plan: QuestionPlan) -> bool:
        # Payload is needed to recognize this intent; handle() performs the exact check.
        return True

    def handle(self, ctx: ChatContext) -> ChatResponse | None:
        intent = self._intent(ctx.payload.message)
        if intent is None:
            return None
        relation_type, label = intent
        rows = ctx.repo.relation_target_ranking(relation_type, limit=5)
        if not rows:
            return ctx.respond(
                f"Snapshot hiện tại không có cạnh {relation_type} hướng tới CLB.",
                grounded=False,
                search_mode="global",
            )
        lines = [
            f"{index}. {row['entity'].name}: {row['edge_count']} cạnh {relation_type}"
            for index, row in enumerate(rows, 1)
        ]
        explanation = (
            "Tôi hiểu ‘chuyển nhượng nhiều nhất’ là CLB nhận nhiều cạnh "
            "TRANSFERRED_TO nhất; graph hiện không biểu diễn đầy đủ CLB bán và phí chuyển nhượng."
            if relation_type == "TRANSFERRED_TO"
            else f"Xếp hạng theo số cạnh {relation_type} hướng tới CLB."
        )
        maximum = rows[0]["edge_count"]
        leaders = [row["entity"].name for row in rows if row["edge_count"] == maximum]
        leader_text = " và ".join(leaders)
        conclusion = (
            f"**{leader_text}** đồng hạng cao nhất về số lần {label} trong snapshot"
            if len(leaders) > 1
            else f"**{leader_text}** là CLB {label} nhiều nhất trong snapshot"
        )
        return ctx.respond(
            f"{conclusion}, với **{maximum}** cạnh.\n\nTop 5:\n" + "\n".join(lines)
            + f"\n\n{explanation}",
            grounded=True,
            grounding_status="fully_grounded",
            reasoning_type="network_analysis",
            search_mode="global",
            network_insights=[
                f"{row['entity'].name}: {relation_type}={row['edge_count']}" for row in rows
            ],
        )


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
        else:
            try:
                answer = ctx.generate(
                    ctx.system_prompt, self._generation_input(ctx, grounded), generation.max_tokens,
                )
            except ChatProviderError:
                if not grounded.fallback_answer:
                    raise
                answer = grounded.fallback_answer

        result = finalize_grounding(
            answer, grounded, insufficient_message=generation.insufficient_evidence_message,
        )
        return ctx.respond(
            result.answer,
            grounded=result.grounded,
            grounding_status=result.status,
            reasoning_type=grounded.reasoning_type,
            hops=min((path.hops for path in grounded.paths), default=0),
            entities=grounded.entities,
            # Câu "không đủ dữ liệu" không dựa vào nguồn nào, nên không kèm nguồn.
            citations=grounded.citations if result.status != "insufficient_evidence" else [],
            paths=grounded.paths,
            network_insights=grounded.network_insights,
            search_mode=grounded.search_mode,
            community_reports=grounded.community_reports,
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
    GlobalSearchHandler(),
    MetricComparisonHandler(),
    MetricRankingHandler(),
    SnapshotDateHandler(),
    TeammateCountHandler(),
    ClarificationHandler(),
    GraphRagHandler(),
)


def dispatch(ctx: ChatContext, handlers: Sequence[IntentHandler] = HANDLERS) -> ChatResponse:
    for handler in handlers:
        if handler.matches(ctx.plan) and (response := handler.handle(ctx)) is not None:
            return response
    raise RuntimeError("Không có handler nào xử lý được kế hoạch câu hỏi")
