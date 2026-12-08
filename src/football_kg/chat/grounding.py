"""Kiểm tra hậu kỳ câu trả lời: citation hợp lệ và mức độ dẫn chứng.

Tách khỏi ChatService để test độc lập với LLM và Neo4j.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from football_kg.chat.retrieval import GroundedContext


GroundingStatus = Literal["fully_grounded", "partially_grounded", "insufficient_evidence"]

_CITATION_GROUP = re.compile(r"\[([0-9,\s]+)\]")


@dataclass(frozen=True)
class GroundingResult:
    answer: str
    status: GroundingStatus

    @property
    def grounded(self) -> bool:
        return self.status != "insufficient_evidence"


def citation_indexes(text: str) -> set[int]:
    """Các số citation trong câu trả lời, gồm cả dạng gộp như ``[1, 2]``."""
    return {
        int(value)
        for group in _CITATION_GROUP.findall(text)
        for value in re.findall(r"\d+", group)
    }


def finalize_grounding(
    answer: str,
    grounded: GroundedContext,
    *,
    insufficient_message: str,
) -> GroundingResult:
    """Chọn câu trả lời cuối cùng và xếp loại mức độ dẫn chứng.

    1. LLM không trích nguồn, hoặc trích số không tồn tại, thì dùng câu trả lời tất định
       ``fallback_answer``.
    2. Xếp loại fully / partially / insufficient theo citation còn hợp lệ.
    """
    fallback = grounded.fallback_answer

    available = {citation.index for citation in grounded.citations}
    cited = citation_indexes(answer)
    if fallback and (not cited & available or cited - available):
        answer = fallback
        cited = citation_indexes(answer)
    valid = cited & available
    has_invalid = bool(cited - available)

    relationship_ok = grounded.fact_count > 0 and bool(valid)
    analytics_ok = grounded.analytics_fact_count > 0
    status: GroundingStatus
    if (
        (relationship_ok or analytics_ok)
        and not has_invalid
        and (grounded.fact_count == 0 or relationship_ok)
    ):
        status = "partially_grounded" if grounded.partial_answer else "fully_grounded"
    elif valid and not has_invalid:
        status = "partially_grounded"
    else:
        status = "insufficient_evidence"
        answer = grounded.insufficient_answer or insufficient_message
    return GroundingResult(answer=answer, status=status)
