"""Isolated, deterministic Global Search planner and renderer.

This module is the only place that interprets snapshot-wide questions added after
the main chatbot.  Returning ``None`` is part of the contract: all pre-existing
Local Search and multi-hop handlers then run unchanged.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from football_kg.chat.entity_resolution import normalize
from football_kg.chat.understanding import QuestionPlan

if TYPE_CHECKING:
    from football_kg.chat.handlers import ChatContext


class GlobalIntent(StrEnum):
    RELATION_TARGET_RANKING = "relation_target_ranking"
    COMMUNITY_DENSITY = "community_density"
    COMMUNITY_CORE = "community_core"
    COMMUNITY_SINGLETONS = "community_singletons"
    COMMUNITY_COMPARE = "community_compare"
    COMMUNITY_DOMINANT_RELATIONS = "community_dominant_relations"
    COMMUNITY_TRANSFER = "community_transfer"
    COMMUNITY_LARGE_SPARSE = "community_large_sparse"
    PAGERANK_NUCLEUS = "pagerank_nucleus"


@dataclass(frozen=True)
class GlobalQueryPlan:
    intent: GlobalIntent
    limit: int = 5
    relation_type: str | None = None
    interpretation: str | None = None


_RELATIONS = (
    ("TRANSFERRED_TO", ("chuyen nhuong", "chuyen den"), "nhận chuyển nhượng"),
    ("LOANED_TO", ("cho muon", "muon cau thu"), "nhận cầu thủ cho mượn"),
    ("PLAYED_FOR", ("thi dau", "choi cho", "played for", "played_for"), "được ghi nhận PLAYED_FOR"),
)


def plan_global_query(question: str) -> GlobalQueryPlan | None:
    """Return an allow-listed query plan, never free-form Cypher or a guessed metric."""
    text = normalize(question)
    if (
        re.search(r"\bpagerank\b", text)
        and re.search(r"\bhat nhan\b", text)
        and re.search(r"\b(?:cong dong|community)\b", text)
    ):
        return GlobalQueryPlan(GlobalIntent.PAGERANK_NUCLEUS, limit=10)

    club_ranking = re.search(r"\b(?:clb|cau lac bo|doi bong|club)\b", text) and re.search(
        r"\b(?:nhieu(?:\s+\w+){0,5}\s+nhat|top|xep hang|lon nhat)\b", text
    )
    if club_ranking:
        relation = next(
            (
                (relation_type, label)
                for relation_type, terms, label in _RELATIONS
                if any(term in text for term in terms)
            ),
            None,
        )
        if relation:
            relation_type, label = relation
            interpretation = (
                "Tôi hiểu ‘chuyển nhượng nhiều nhất’ là CLB nhận nhiều cạnh "
                "TRANSFERRED_TO nhất; graph không biểu diễn đầy đủ CLB bán và phí chuyển nhượng."
                if relation_type == "TRANSFERRED_TO"
                else f"Xếp hạng theo số cạnh {relation_type} hướng tới CLB."
            )
            return GlobalQueryPlan(
                GlobalIntent.RELATION_TARGET_RANKING,
                relation_type=relation_type,
                interpretation=f"{label}|{interpretation}",
            )

    if not re.search(r"\b(?:cong dong|community|nhom)\b", text):
        return None
    patterns = (
        (GlobalIntent.COMMUNITY_TRANSFER, r"^(?=.*\b(?:chuyen nhuong|transferred to)\b)(?=.*\bnhieu(?:\s+\w+){0,5}\s+nhat\b)"),
        (GlobalIntent.COMMUNITY_DENSITY, r"\bmat do\b.*\b(?:cao nhat|lon nhat)\b"),
        (GlobalIntent.COMMUNITY_CORE, r"\bhat nhan\b.*\b(?:manh nhat|cao nhat|lon nhat)\b"),
        (GlobalIntent.COMMUNITY_SINGLETONS, r"\b(?:chi gom|chi co|gom)\s+(?:1|mot)\s+(?:node|nut|thuc the)\b"),
        (GlobalIntent.COMMUNITY_COMPARE, r"\bso sanh\b.*\b(?:3|ba)\b.*\b(?:lon nhat|lon)\b"),
        (GlobalIntent.COMMUNITY_DOMINANT_RELATIONS, r"\bquan he\b.*\b(?:chu dao|pho bien|nhieu nhat)\b"),
        (GlobalIntent.COMMUNITY_LARGE_SPARSE, r"\bnhieu canh\b.*\bmat do thap\b"),
    )
    intent = next((intent for intent, pattern in patterns if re.search(pattern, text)), None)
    return GlobalQueryPlan(intent) if intent else None


class GlobalSearchHandler:
    """Single integration point; unsupported questions fall through to main handlers."""

    name = "global_search"

    def matches(self, plan: QuestionPlan) -> bool:
        return True

    def handle(self, ctx: ChatContext):
        plan = plan_global_query(ctx.payload.message)
        if plan is None:
            return None
        if plan.intent == GlobalIntent.RELATION_TARGET_RANKING:
            return _relation_ranking(ctx, plan)
        if plan.intent == GlobalIntent.PAGERANK_NUCLEUS:
            return _pagerank_nucleus(ctx, plan)
        return _community_analysis(ctx, plan)


def _relation_ranking(ctx: ChatContext, plan: GlobalQueryPlan):
    rows = ctx.repo.relation_target_ranking(plan.relation_type, limit=plan.limit)
    if not rows:
        return ctx.respond(
            f"Snapshot hiện tại không có cạnh {plan.relation_type} hướng tới CLB.",
            grounded=False,
            search_mode="global",
        )
    label, explanation = (plan.interpretation or "quan hệ|").split("|", 1)
    maximum = rows[0]["edge_count"]
    leaders = [row["entity"].name for row in rows if row["edge_count"] == maximum]
    leader_text = " và ".join(leaders)
    conclusion = (
        f"**{leader_text}** đồng hạng cao nhất về số lần {label} trong snapshot"
        if len(leaders) > 1
        else f"**{leader_text}** là CLB {label} nhiều nhất trong snapshot"
    )
    lines = [
        f"{index}. {row['entity'].name}: {row['edge_count']} cạnh {plan.relation_type}"
        for index, row in enumerate(rows, 1)
    ]
    return ctx.respond(
        f"{conclusion}, với **{maximum}** cạnh.\n\nTop {len(rows)}:\n"
        + "\n".join(lines)
        + f"\n\n{explanation}",
        grounded=True,
        grounding_status="fully_grounded",
        reasoning_type="network_analysis",
        search_mode="global",
        network_insights=[
            f"{row['entity'].name}: {plan.relation_type}={row['edge_count']}" for row in rows
        ],
    )


def _pagerank_nucleus(ctx: ChatContext, plan: GlobalQueryPlan):
    rows = ctx.repo.pagerank_nucleus(limit=plan.limit)
    if not rows:
        return ctx.respond("Snapshot chưa có PageRank hoặc local k-core cộng đồng.", grounded=False)
    lines = [
        f"{index}. **{row['entity'].name}** — PageRank={row['pagerank']:.8f}, "
        f"{row['community_id']}, k-core={row['community_core_number']}"
        for index, row in enumerate(rows, 1)
    ]
    return ctx.respond(
        "Các thực thể vừa thuộc hạt nhân cộng đồng vừa có PageRank cao nhất:\n"
        + "\n".join(lines),
        grounded=True,
        grounding_status="fully_grounded",
        reasoning_type="network_analysis",
        search_mode="global",
        entities=[row["entity"] for row in rows],
        network_insights=[
            f"{row['entity'].name}: pagerank={row['pagerank']}, "
            f"community={row['community_id']}, core={row['community_core_number']}"
            for row in rows
        ],
    )


def _community_analysis(ctx: ChatContext, plan: GlobalQueryPlan):
    rows = ctx.repo.community_statistics()
    if not rows:
        return ctx.respond("Snapshot chưa có thống kê cộng đồng.", grounded=False)
    intent = plan.intent
    if intent == GlobalIntent.COMMUNITY_SINGLETONS:
        count = sum(row["node_count"] == 1 for row in rows)
        return ctx.respond(
            f"Có **{count}** cộng đồng chỉ gồm một node, trên tổng số **{len(rows)}** cộng đồng.",
            grounded=True,
            grounding_status="fully_grounded",
            reasoning_type="network_analysis",
            search_mode="global",
            network_insights=[f"singleton_communities={count}", f"community_count={len(rows)}"],
        )

    selected: list[dict[str, Any]]
    if intent == GlobalIntent.COMMUNITY_DENSITY:
        selected = sorted(
            (row for row in rows if row["node_count"] > 1),
            key=lambda row: (-row["density"], -row["node_count"], row["community_id"]),
        )[: plan.limit]
        heading = "Các cộng đồng có mật độ nội bộ cao nhất"
    elif intent == GlobalIntent.COMMUNITY_CORE:
        selected = sorted(
            rows,
            key=lambda row: (-row["max_core_number"], -row["nucleus_size"], -row["node_count"]),
        )[: plan.limit]
        heading = "Các cộng đồng có hạt nhân k-core mạnh nhất"
    elif intent == GlobalIntent.COMMUNITY_TRANSFER:
        selected = sorted(
            rows,
            key=lambda row: (-dict(row["relation_counts"]).get("TRANSFERRED_TO", 0), -row["node_count"]),
        )[: plan.limit]
        heading = "Các cộng đồng có nhiều cạnh TRANSFERRED_TO nhất"
    elif intent == GlobalIntent.COMMUNITY_LARGE_SPARSE:
        densities = sorted(row["density"] for row in rows if row["node_count"] > 1)
        median = densities[len(densities) // 2] if densities else 0.0
        selected = sorted(
            (row for row in rows if row["density"] <= median),
            key=lambda row: (-row["edge_count"], row["density"]),
        )[: plan.limit]
        heading = "Cộng đồng nhiều cạnh nhưng có mật độ dưới trung vị"
    else:
        result_limit = 3 if intent == GlobalIntent.COMMUNITY_COMPARE else plan.limit
        selected = sorted(rows, key=lambda row: (-row["node_count"], row["community_id"]))[:result_limit]
        heading = (
            "So sánh ba cộng đồng lớn nhất"
            if intent == GlobalIntent.COMMUNITY_COMPARE
            else "Quan hệ chủ đạo trong các cộng đồng lớn"
        )

    rendered, insights = [], []
    for index, row in enumerate(selected, 1):
        relations = dict(row["relation_counts"])
        dominant = next(iter(row["relation_counts"]), ("không có", 0))
        extra = (
            f", TRANSFERRED_TO={relations.get('TRANSFERRED_TO', 0)}"
            if intent == GlobalIntent.COMMUNITY_TRANSFER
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
