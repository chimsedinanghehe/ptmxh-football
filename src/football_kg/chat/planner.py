"""Planner LLM-first: một lần gọi model ra một truy vấn có kiểu, thử lại tối đa một lần.

Model nhận câu hỏi, trạng thái lượt trước (do server tạo) và vài lượt hội thoại gần nhất,
trả về ``PlannerOutput`` theo JSON schema. Code không đoán lại ý định bằng từ khóa: khi
output sai, model được báo đúng lỗi để tự sửa; sai lần nữa thì hỏi lại người dùng.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import ValidationError

from football_kg.api.schemas import ChatRequest, ChatState, ChatStateEntity, ChatTurn
from football_kg.chat import messages
from football_kg.chat.binding import NAME_ERROR, SpecError, Turn, ask_for_entity, bind
from football_kg.chat.entity_resolution import EntityNameIndex
from football_kg.chat.query_spec import RELATION_HELP, PlannerOutput, planner_json_schema
from football_kg.chat.question_plan import QuestionPlan
from football_kg.config import ChatRetrievalSection


Generate = Callable[..., str]
HISTORY_TURNS = 4
TURN_CHARS = 300
MAX_ATTEMPTS = 2
SCHEMA = planner_json_schema()


@dataclass(frozen=True)
class PlannedTurn:
    plan: QuestionPlan
    output: PlannerOutput | None
    attempts: int
    error: str | None = None


def next_state(planned: PlannedTurn, results: list[ChatStateEntity]) -> ChatState:
    """Trạng thái gửi kèm câu trả lời: truy vấn vừa chạy, thực thể đã phân giải, kết quả đã hiện."""
    return ChatState(
        query=planned.output.query.model_dump(exclude_defaults=True) if planned.output else None,
        entities=[
            ChatStateEntity(entity_id=item.summary.entity_id, name=item.summary.name)
            for item in planned.plan.entities
        ],
        results=results,
    )


def latest_state(history: list[ChatTurn]) -> ChatState | None:
    """Trạng thái của câu trả lời gần nhất; lượt cũ hơn đã bị lượt sau thay thế."""
    for turn in reversed(history):
        if turn.role == "assistant":
            return turn.state
    return None


def planner_input(question: str, history: list[ChatTurn], state: ChatState | None) -> dict:
    previous = None
    if state is not None:
        previous = {
            "query": state.query,
            "entities": [item.name for item in state.entities],
            "results": [f"{number}. {item.name}" for number, item in enumerate(state.results, 1)],
        }
    return {
        "previous": previous,
        "history": [
            {"role": turn.role, "content": turn.content[:TURN_CHARS]}
            for turn in history[-HISTORY_TURNS:]
        ],
        "question": question,
    }


def planner_prompt(base: str) -> str:
    """Prompt từ file cộng danh sách quan hệ sinh từ query_spec, để hai nơi không lệch nhau."""
    relations = "\n".join(f"- {key}: {text}" for key, text in RELATION_HELP.items())
    return f"{base}\n\nrelation values:\n{relations}"


def parse_output(raw: str) -> PlannerOutput:
    text = re.sub(r"\A```(?:json)?\s*|\s*```\Z", "", raw.strip(), flags=re.IGNORECASE)
    return PlannerOutput.model_validate_json(text)


def plan_turn(
    generate: Generate,
    prompt: str,
    payload: ChatRequest,
    history: list[ChatTurn],
    index: EntityNameIndex,
    settings: ChatRetrievalSection,
    log: Callable[[str], None] = lambda _: None,
) -> PlannedTurn:
    state = latest_state(history)
    turn = Turn(payload=payload, history=history, state=state)
    request = planner_input(payload.message, history, state)
    error, output = None, None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        raw = generate(prompt, json.dumps(request, ensure_ascii=False), 400, schema=SCHEMA)
        try:
            output = None
            output = parse_output(raw)
            return PlannedTurn(bind(output, turn, index, settings), output, attempt)
        except (ValidationError, SpecError, ValueError) as exc:
            error = _short_error(exc)
            log(f"planner-rejected attempt={attempt}: {error}")
            request = {**request, "previous_attempt": {"output": raw[:600], "error": error}}
    if output is not None and NAME_ERROR in (error or ""):
        # Hai lần đều chỉ ra một tên không có trong hội thoại: thiếu người/CLB, không phải câu lạ.
        return PlannedTurn(ask_for_entity(output), None, MAX_ATTEMPTS, error)
    plan = QuestionPlan(response_note=messages.UNSUPPORTED_REQUEST)
    return PlannedTurn(plan, None, MAX_ATTEMPTS, error)


def _short_error(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(
            f"{'.'.join(map(str, item['loc']))}: {item['msg']}" for item in exc.errors()[:3]
        )
    return str(exc)[:300]
