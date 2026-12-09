from __future__ import annotations

import pytest

import football_kg.api  # noqa: F401  (initialize API before importing the chat package)
from football_kg.chat.global_search import GlobalIntent, plan_global_query


@pytest.mark.parametrize(
    ("question", "intent"),
    [
        ("CLB nào chuyển nhượng nhiều nhất?", GlobalIntent.RELATION_TARGET_RANKING),
        ("CLB nào có nhiều quan hệ PLAYED_FOR nhất?", GlobalIntent.RELATION_TARGET_RANKING),
        ("Cộng đồng nào có mật độ cao nhất?", GlobalIntent.COMMUNITY_DENSITY),
        ("Cộng đồng nào có hạt nhân mạnh nhất?", GlobalIntent.COMMUNITY_CORE),
        ("Có bao nhiêu cộng đồng chỉ có một node?", GlobalIntent.COMMUNITY_SINGLETONS),
        ("So sánh ba cộng đồng lớn nhất", GlobalIntent.COMMUNITY_COMPARE),
        ("Quan hệ chủ đạo trong các cộng đồng lớn là gì?", GlobalIntent.COMMUNITY_DOMINANT_RELATIONS),
        ("Cộng đồng nào có nhiều chuyển nhượng nhất?", GlobalIntent.COMMUNITY_TRANSFER),
        ("Cộng đồng nào có nhiều cạnh nhưng mật độ thấp?", GlobalIntent.COMMUNITY_LARGE_SPARSE),
        (
            "Những thực thể nào vừa có PageRank cao vừa thuộc hạt nhân cộng đồng?",
            GlobalIntent.PAGERANK_NUCLEUS,
        ),
    ],
)
def test_global_query_contract(question: str, intent: GlobalIntent) -> None:
    plan = plan_global_query(question)
    assert plan is not None
    assert plan.intent == intent


@pytest.mark.parametrize(
    "question",
    [
        "Messi từng thi đấu cho câu lạc bộ nào?",
        "Tìm đường nối Messi với Pep Guardiola",
        "Ronaldo và Messi có từng là đồng đội không?",
    ],
)
def test_local_and_multihop_questions_are_not_intercepted(question: str) -> None:
    assert plan_global_query(question) is None
