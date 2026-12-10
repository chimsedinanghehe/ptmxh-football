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
# Khoảng trắng phân cách hàng nghìn ("19 876"): dấu cách, NBSP (U+00A0), narrow NBSP (U+202F).
_GROUP_SPACE = "[ " + chr(0x00A0) + chr(0x202F) + "]"
_NUMBER = re.compile(
    rf"(?<![\w.,])(?:\d{{1,3}}(?:{_GROUP_SPACE}\d{{3}})+(?![\d.,])|\d+(?:[.,]\d+)*)(?!\w)"
)
_LIST_MARKER = re.compile(r"^\s*\d+[.)]\s", re.MULTILINE)
_YEAR = re.compile(r"\b(?:1[89]|20)\d{2}\b")
_SEASON = re.compile(r"\b((?:19|20)\d{2})\s*[/–-]\s*(\d{2})\b")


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


def _readings(token: str) -> set[tuple[float, int]]:
    """(giá trị, số chữ số thập phân) mà một số có thể mang: "3.540" là 3540 hoặc 3,54."""
    token = re.sub(_GROUP_SPACE, "", token)
    readings = {(float(re.sub(r"[.,]", "", token)), 0)}
    head, separator, tail = max(token.rpartition("."), token.rpartition(","), key=lambda part: len(part[0]))
    if separator:
        readings.add((float(re.sub(r"[.,]", "", head) + "." + tail), len(tail)))
    return readings


def unsupported_numbers(answer: str, sources: str) -> list[str]:
    """Các số trong câu trả lời không khớp (kể cả sau làm tròn) với số nào trong ``sources``."""
    known = [value for token in _NUMBER.findall(sources) for value, _ in _readings(token)]
    body = _LIST_MARKER.sub("", _CITATION_GROUP.sub("", answer))
    return [
        token
        for token in _NUMBER.findall(body)
        if not any(
            abs(value - candidate) <= 0.5 * 10 ** -places
            for value, places in _readings(token)
            for candidate in known
        )
    ]


def numbers_outside_snapshot(answer: str, grounded: GroundedContext, question: str) -> list[str]:
    """Câu trả lời chỉ dựa trên số liệu snapshot (không có citation để kiểm): các con số không
    lấy từ số liệu đã đưa cho người viết hoặc từ câu hỏi. Ngữ cảnh có quan hệ thì không áp dụng."""
    if grounded.fact_count or not grounded.analytics_fact_count:
        return []
    return unsupported_numbers(answer, f"{grounded.text}\n{question}")


def years_outside(answer: str, known: str) -> list[str]:
    """Năm (sinh, mất, thành lập...) trong câu trả lời không xuất hiện trong ``known``.

    Mùa "2015/16" trong ``known`` cũng cho năm 2016, để "mùa 2015/2016" không bị coi là bịa.
    """
    seen = set(_YEAR.findall(known)) | {
        f"{start[:2]}{end}" for start, end in _SEASON.findall(known)
    }
    return [year for year in _YEAR.findall(_CITATION_GROUP.sub("", answer)) if year not in seen]


def finalize_grounding(
    answer: str,
    grounded: GroundedContext,
    *,
    question: str,
    insufficient_message: str,
) -> GroundingResult:
    """Chọn câu trả lời cuối cùng và xếp loại mức độ dẫn chứng.

    1. LLM không trích nguồn, hoặc trích số không tồn tại, thì dùng câu trả lời tất định
       ``fallback_answer``.
    2. Xếp loại fully / partially / insufficient theo citation còn hợp lệ.
    """
    fallback = grounded.fallback_answer
    if not grounded.citations and grounded.fact_count == 0 and grounded.analytics_fact_count > 0:
        # Số liệu snapshot không có nguồn nào để trích: dấu [n] model tự thêm không trỏ tới đâu.
        # Bỏ dấu đi; độ tin cậy của câu trả lời do bước đối chiếu con số bên dưới quyết định.
        answer = re.sub(rf"\s*{_CITATION_GROUP.pattern}", "", answer)

    available = {citation.index for citation in grounded.citations}
    cited = citation_indexes(answer)
    if fallback and (not cited & available or cited - available):
        answer = fallback
        cited = citation_indexes(answer)
    valid = cited & available
    has_invalid = bool(cited - available)

    relationship_ok = grounded.fact_count > 0 and bool(valid)
    analytics_ok = grounded.analytics_fact_count > 0 and not numbers_outside_snapshot(
        answer, grounded, question,
    )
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
