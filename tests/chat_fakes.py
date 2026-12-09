"""Model giả cho test chat: trả output planner cho lượt lập kế hoạch, văn xuôi cho lượt writer."""

from __future__ import annotations

import json
from types import SimpleNamespace

# Chỉ input của writer có mục này (handlers._writer_input); input planner là JSON.
WRITER_MARK = "LATEST QUESTION:"


def is_planner_call(text: str) -> bool:
    return WRITER_MARK not in text


def planned(op: str, *, turn: str = "new", **fields) -> str:
    return json.dumps({"turn": turn, "query": {"op": op, **fields}}, ensure_ascii=False)


def relations(*entities: str, relation: str = "played_for", **fields) -> str:
    return planned("relations", entities=list(entities), relation=relation, **fields)


def scripted_client(planner: str, writer: str = "") -> tuple[SimpleNamespace, list[str]]:
    """Client kiểu Responses API; ``calls`` ghi input của mọi lần gọi theo thứ tự."""
    calls: list[str] = []

    def create(**kwargs):
        calls.append(kwargs["input"])
        return SimpleNamespace(output_text=planner if is_planner_call(kwargs["input"]) else writer)

    return SimpleNamespace(responses=SimpleNamespace(create=create)), calls
