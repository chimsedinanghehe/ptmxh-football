"""Bộ đánh giá hành vi người dùng. Cấu trúc được kiểm tra ngay cả khi API được bỏ qua.

Từ thư mục BTL, với Neo4j và model đã cấu hình:
    $env:PYTHONIOENCODING = 'utf-8'
    $env:FOOTBALL_KG_CHAT_USER_EVAL = 'pilot'  # nhóm đại diện, hoặc 'all'
    python -m pytest -q -s --tb=short tests/test_chat_user_scenarios.py

Các câu trả lời trong history là dữ liệu kiểm thử. Ca có replay dùng lượt
trả lời thật. Kiểm tra tự động không thay thế đối chiếu từng khẳng định với nguồn.
"""

import os
import re
import sys
import unicodedata
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from unittest.mock import patch

import pyarrow.parquet as pq
import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field

from football_kg.api.main import create_app
from football_kg.api.schemas import ChatResponse
from football_kg.chat import handlers, service
from football_kg.chat.retrieval import GroundedContext
from football_kg.chat.question_plan import QuestionPlan


ROOT = Path(__file__).resolve().parents[1]
CATALOG = Path(__file__).parent / "fixtures" / "chat_user_scenarios.yaml"
MODE = os.getenv("FOOTBALL_KG_CHAT_USER_EVAL", "").strip().lower()
GROUP_COUNTS = {
    "direct": 30,
    "follow_up": 30,
    "noisy": 15,
    "comparison": 10,
    "network": 10,
    "uncertain": 5,
}
RELATION_ROUTES = {
    "played_for_club": {"PLAYED_FOR", "LOANED_TO"},
    "managed_club": {"MANAGED_CLUB"},
    "teammates": {"TEAMMATE_OF"},
    "transfers": {"TRANSFERRED_TO", "LOANED_TO"},
}
ANALYTICS_ROUTES = {
    "degree",
    "pagerank",
    "overview",
    "relation_counts",
    "community",
    "network_shape",
}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Ranking(StrictModel):
    metric: Literal["pagerank", "degree"]
    order: Literal["lowest", "highest", "exact"]
    scope: Literal["Person"] | None = None
    teammates_of: str | None = None
    limit: int = Field(default=0, ge=0)
    value: int | None = None


class Selection(StrictModel):
    mention: str
    entity: str


class Scenario(StrictModel):
    id: str
    question: str
    intent: str
    entities: list[str] | None = None
    route: str | None = None
    history: list[tuple[str, str]] = Field(default_factory=list)
    outcome: Literal["grounded", "clarify", "insufficient"] = "grounded"
    contains: list[str | int] = Field(default_factory=list)
    forbids: list[str] = Field(default_factory=list)
    fact_terms: list[str] = Field(default_factory=list)
    choices: list[str] = Field(default_factory=list)
    excludes_path: list[str] = Field(default_factory=list)
    ordered: list[str] = Field(default_factory=list)
    ranking: Ranking | None = None
    selection: Selection | None = None
    population: Literal["teammates"] | None = None
    pilot: bool = False
    replay: bool = False


class Suite(StrictModel):
    snapshot: str
    entities: dict[str, str]
    direct: list[Scenario]
    follow_up: list[Scenario]
    noisy: list[Scenario]
    comparison: list[Scenario]
    network: list[Scenario]
    uncertain: list[Scenario]


SUITE = Suite.model_validate(yaml.safe_load(CATALOG.read_text(encoding="utf-8")))
CASES = [case for group in GROUP_COUNTS for case in getattr(SUITE, group)]


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.casefold().replace("đ", "d"))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _contains(text: str, value: str | int) -> bool:
    if isinstance(value, int):
        formatted = f"{value:,}".replace(",", r"[.,\s]")
        return bool(re.search(rf"(?<![\d.,])(?:{value}|{formatted})(?!\d|[.,]\d)", text))
    return f" {_normalize(value)} " in f" {_normalize(text)} "


def _report(text: str) -> None:
    encoding = getattr(sys.stdout, "encoding", None)
    if encoding:
        text = text.encode(encoding, errors="backslashreplace").decode(encoding)
    print(text, flush=True)


def test_chat_user_catalog() -> None:
    assert {group: len(getattr(SUITE, group)) for group in GROUP_COUNTS} == GROUP_COUNTS
    assert len({case.id for case in CASES}) == len(CASES) == 100
    assert len({_normalize(case.question) for case in CASES}) == len(CASES)
    assert all(case.history for case in SUITE.follow_up)
    assert not any(case.history for case in CASES if case not in SUITE.follow_up)
    assert all(any(case.pilot for case in getattr(SUITE, group)) for group in GROUP_COUNTS)
    for case in CASES:
        referenced = set((case.entities or []) + case.choices + case.excludes_path)
        if case.selection:
            assert case.history
            referenced.add(case.selection.entity)
        if case.replay:
            assert case.history
        if case.ranking:
            assert (
                case.ranking.value is not None
                if case.ranking.order == "exact"
                else case.ranking.limit > 0
            )
            if case.ranking.teammates_of:
                referenced.add(case.ranking.teammates_of)
        assert referenced <= SUITE.entities.keys(), f"{case.id}: do thiếu tên trong bảng ID"
        assert case.route in {*RELATION_ROUTES, *ANALYTICS_ROUTES, "path", None}


@dataclass
class Trace:
    plans: list[QuestionPlan] = field(default_factory=list)
    contexts: list[GroundedContext] = field(default_factory=list)

    def capture(self, client: TestClient, payload: dict) -> ChatResponse:
        original_plan = service.ChatService.plan
        original_retrieve = handlers.retrieve_graph_context

        def plan(chat_service, *args, **kwargs):
            planned = original_plan(chat_service, *args, **kwargs)
            self.plans.append(planned.plan)
            return planned

        def retrieve(*args, **kwargs):
            context = original_retrieve(*args, **kwargs)
            self.contexts.append(context)
            return context

        with (
            patch.object(service.ChatService, "plan", plan),
            patch.object(
                handlers,
                "retrieve_graph_context",
                retrieve,
            ),
        ):
            response = client.post("/api/chat", json=payload)
        assert response.status_code == 200, f"API trả HTTP {response.status_code}."
        return ChatResponse.model_validate(response.json())


@pytest.fixture(scope="module")
def chat_client() -> Iterator[TestClient]:
    with TestClient(create_app()) as client:
        status = client.get("/api/chat/status").json()
        assert status["configured"], "Cần kết nối Neo4j và cấu hình model trước."
        assert status["snapshot_id"] == SUITE.snapshot, (
            f"Kỳ vọng dùng snapshot {SUITE.snapshot}, API đang dùng {status['snapshot_id']}."
        )
        print(f"Snapshot: {SUITE.snapshot}; model: {status['provider']}/{status['model']}")
        yield client


@dataclass
class SnapshotOracle:
    nodes: dict
    metrics: dict
    teammates: dict[str, set[str]]
    sourced_targets: dict[tuple[str, str], set[str]]
    mentioned_names: re.Pattern[str]
    alias_to_id: dict[str, str]

    def mentioned_ids(self, answer: str) -> list[str]:
        return list(
            dict.fromkeys(
                self.alias_to_id[match.group()]
                for match in self.mentioned_names.finditer(_normalize(answer))
            )
        )


@pytest.fixture(scope="module")
def snapshot_oracle() -> SnapshotOracle:
    # Cùng thư mục mà neo4j_importer nạp vào Neo4j: chỉ số mạng có thể được tính lại tại chỗ
    # mà snapshot_id không đổi, nên bản sao ở nơi khác sẽ lệch với số API đang trả.
    path = Path(os.getenv(
        "FOOTBALL_KG_CHAT_USER_SNAPSHOT_DIR", str(ROOT / "data" / "snapshots" / SUITE.snapshot),
    ))
    nodes = {row["entity_id"]: row for row in pq.read_table(path / "nodes.parquet").to_pylist()}
    metrics = {
        row["entity_id"]: row for row in pq.read_table(path / "node_metrics.parquet").to_pylist()
    }
    assert {row["snapshot_id"] for row in metrics.values()} == {SUITE.snapshot}
    assert all(nodes[entity_id]["name"] == name for name, entity_id in SUITE.entities.items())
    teammates = defaultdict(set)
    sourced_targets = defaultdict(set)
    for edge in pq.read_table(
        path / "edges.parquet",
        columns=["source_id", "target_id", "relation_type", "evidence_refs"],
    ).to_pylist():
        source, target, kind = edge["source_id"], edge["target_id"], edge["relation_type"]
        if kind == "TEAMMATE_OF":
            teammates[source].add(target)
            teammates[target].add(source)
        if edge["evidence_refs"]:
            sourced_targets[source, kind].add(target)
            if kind == "TEAMMATE_OF":
                sourced_targets[target, kind].add(source)

    aliases = defaultdict(set)
    for identifier, node in nodes.items():
        for label in [node["name"], *(node["aliases"] or [])]:
            alias = _normalize(label)
            if len(alias) >= 3:
                aliases[alias].add(identifier)
    alias_to_id = {key: next(iter(ids)) for key, ids in aliases.items() if len(ids) == 1}
    alternatives = "|".join(re.escape(key) for key in sorted(alias_to_id, key=len, reverse=True))
    return SnapshotOracle(
        nodes, metrics, teammates, sourced_targets, re.compile(rf"\b(?:{alternatives})\b"), alias_to_id
    )


def _check_ranking(answer: str, rule: Ranking, oracle: SnapshotOracle) -> None:
    allowed = {
        identifier: row[rule.metric]
        for identifier, row in oracle.metrics.items()
        if row[rule.metric] is not None
        and (rule.scope is None or oracle.nodes[identifier]["entity_type"] == rule.scope)
        and (
            rule.teammates_of is None
            or identifier in oracle.teammates[SUITE.entities[rule.teammates_of]]
        )
    }
    actual = oracle.mentioned_ids(answer)
    if rule.teammates_of:
        # Tên chủ thể có thể xuất hiện trong câu dẫn nhưng không thuộc danh sách kết quả.
        actual = [
            identifier for identifier in actual if identifier != SUITE.entities[rule.teammates_of]
        ]
    if rule.order == "exact":
        expected = {identifier for identifier, value in allowed.items() if value == rule.value}
        assert set(actual) == expected, f"Thực thể có {rule.metric} bằng {rule.value}: {expected}"
        return

    reverse = rule.order == "highest"
    expected_values = sorted(allowed.values(), reverse=reverse)[: rule.limit]
    assert len(actual) == len(expected_values), (
        f"Kỳ vọng {len(expected_values)} thực thể, nhận {actual}."
    )
    assert all(identifier in allowed for identifier in actual), "Có thực thể ngoài nhóm được hỏi."
    assert [allowed[identifier] for identifier in actual] == expected_values, (
        f"Kỳ vọng thứ tự {rule.order} theo {rule.metric}: {expected_values}."
    )


def _user_turn(message: str) -> dict[str, str]:
    return {"role": "user", "content": message}


def _exercise(client: TestClient, case: Scenario) -> tuple[ChatResponse, Trace]:
    history = []
    preceding = None
    for message, seeded_answer in case.history:
        if case.replay:
            preceding = Trace().capture(client, {"message": message, "history": history})
        history.extend(
            [
                _user_turn(message),
                {"role": "assistant", "content": preceding.answer if preceding else seeded_answer},
            ]
        )
    question = case.question
    selections = []
    if case.selection:
        if preceding:
            assert preceding.clarification is not None, "Lượt chọn cần câu hỏi xác nhận trước đó."
            assert any(
                item.entity_id == SUITE.entities[case.selection.entity]
                for item in preceding.clarification.choices
            )
        question = case.history[-1][0]
        history = history[:-2]
        selections = [
            {
                "mention": case.selection.mention,
                "entity_id": SUITE.entities[case.selection.entity],
            }
        ]
    trace = Trace()
    result = trace.capture(
        client, {"message": question, "history": history, "entity_selections": selections}
    )
    return result, trace


def _score(
    case: Scenario, result: ChatResponse, trace: Trace, request: pytest.FixtureRequest
) -> list[str]:
    issues: list[str] = []
    answer = result.answer
    entity_ids = {item.entity_id for item in result.entities}
    if case.entities is not None and entity_ids != {SUITE.entities[name] for name in case.entities}:
        issues.append(f"Thực thể: kỳ vọng {case.entities}, nhận {sorted(entity_ids)}.")

    plan = trace.plans[-1] if trace.plans else None
    if case.route in RELATION_ROUTES and (
        not plan or plan.relation_types != RELATION_ROUTES[case.route]
    ):
        issues.append(
            f"Ý định: kỳ vọng {case.route}, nhận bộ lọc {sorted(plan.relation_types) if plan else []}."
        )
    if case.route in ANALYTICS_ROUTES and (not plan or case.route not in plan.analytics_categories):
        issues.append(f"Ý định: thiếu nhóm phân tích {case.route}.")
    if case.route == "path":
        excluded = {SUITE.entities[name] for name in case.excludes_path}
        expected = {SUITE.entities[name] for name in (case.entities or [])}
        valid = any(
            1 <= path.hops <= 4
            and len(path.nodes) == path.hops + 1
            and (not expected or {path.nodes[0].entity_id, path.nodes[-1].entity_id} == expected)
            and not (excluded & {node.entity_id for node in path.nodes})
            for path in result.paths
        )
        if not valid:
            issues.append("Truy xuất: thiếu đường đi đúng hai đầu và điều kiện loại trừ.")

    context = trace.contexts[-1] if trace.contexts else None
    # Tách phần quan hệ khỏi dẫn chứng văn bản để tránh khớp tên cạnh trong câu nguồn.
    facts = [
        line
        for line in (context.text.splitlines() if context else [])
        if re.search(r"--[A-Z_]+-->", line) and re.search(r"\[\d+\]", line)
    ]
    for term in case.fact_terms:
        if not any(term in line for line in facts):
            issues.append(f"Truy xuất: thiếu quan hệ có dẫn chứng {term}.")
    if case.outcome == "grounded" and not result.grounded:
        issues.append(f"Câu trả lời: kỳ vọng có dữ liệu, nhận {result.grounding_status}.")
    if case.outcome == "clarify":
        if result.grounded or (result.clarification is None and "?" not in answer):
            issues.append("Câu trả lời: cần hỏi lại người dùng.")
        allowed = (
            {item.entity_id for item in result.clarification.choices}
            if result.clarification
            else set()
        )
        if not {SUITE.entities[name] for name in case.choices} <= allowed:
            issues.append(f"Câu hỏi lại thiếu ứng viên {case.choices}.")
    if case.outcome == "insufficient" and (result.grounded or result.clarification is not None):
        issues.append("Câu trả lời: cần nói rõ dữ liệu chưa đủ để kết luận.")

    cited = {
        int(number)
        for block in re.findall(r"\[([\d,\s]+)\]", answer)
        for number in re.findall(r"\d+", block)
    }
    if not cited <= {citation.index for citation in result.citations}:
        issues.append("Dẫn chứng: có số nguồn không tồn tại trong phản hồi.")
    if case.outcome == "grounded" and (case.route in {*RELATION_ROUTES, "path"} or case.fact_terms):
        if not cited or not facts:
            issues.append("Dẫn chứng: cần quan hệ truy xuất được và trích dẫn trong câu trả lời.")
    for required in case.contains:
        if not _contains(answer, required):
            issues.append(f"Câu trả lời: thiếu dữ kiện kỳ vọng {required!r}.")
    for forbidden in case.forbids:
        if _contains(answer, forbidden):
            issues.append(f"Câu trả lời: có chi tiết ngoài điều kiện {forbidden!r}.")
    if case.ordered:
        positions = [_normalize(answer).find(_normalize(name)) for name in case.ordered]
        if -1 in positions or positions != sorted(positions):
            issues.append(f"Ngữ cảnh: cần đảo đúng danh sách đã có {case.ordered}.")
    single_subject_relation = case.route in RELATION_ROUTES and len(case.entities or []) == 1
    if result.grounded and (case.ranking or case.population or single_subject_relation):
        oracle = request.getfixturevalue("snapshot_oracle")
        if single_subject_relation:
            subject = SUITE.entities[case.entities[0]]
            kinds = RELATION_ROUTES[case.route]
            allowed = set().union(*(oracle.sourced_targets[subject, kind] for kind in kinds))
            expected_type = "Person" if case.route == "teammates" else "Club"
            unverified = [
                oracle.nodes[identifier]["name"] for identifier in oracle.mentioned_ids(answer)
                if identifier != subject and identifier not in allowed
                and oracle.nodes[identifier]["entity_type"] == expected_type
            ]
            if unverified:
                issues.append(f"Câu trả lời: thêm thực thể không có quan hệ phù hợp trong snapshot {unverified}.")
        if case.ranking:
            try:
                _check_ranking(answer, case.ranking, oracle)
            except AssertionError as exc:
                issues.append(f"Xếp hạng từ dữ liệu gốc: {exc}")
        if case.population == "teammates":
            counts = (
                [len(oracle.teammates[SUITE.entities[name]]) for name in case.entities]
                if case.entities
                else [len(oracle.teammates)]
            )
            if not all(_contains(answer, number) for number in counts):
                issues.append(f"Số người phân biệt trong dữ liệu gốc: {counts}.")
    return issues


def _disabled(case: Scenario) -> bool:
    return not (MODE == "all" or (MODE == "pilot" and case.pilot))


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            case,
            id=case.id,
            marks=pytest.mark.skipif(
                _disabled(case),
                reason="Bật FOOTBALL_KG_CHAT_USER_EVAL=pilot hoặc all để gọi model.",
            ),
        )
        for case in CASES
    ],
)
def test_chat_user_scenario(
    chat_client: TestClient, case: Scenario, request: pytest.FixtureRequest
) -> None:
    _report(f"\n[{case.id}] {case.question}\n  Kỳ vọng: {case.intent}")
    result, trace = _exercise(chat_client, case)
    _report(f"  Câu trả lời: {result.answer}")
    _report(f"  Thực thể: {[item.name for item in result.entities]}")
    _report(f"  Trạng thái: {result.grounding_status}; nguồn: {len(result.citations)}")
    if trace.plans:
        current = trace.plans[-1]
        _report(
            f"  Bộ lọc: {sorted(current.relation_types)}; phân tích: {sorted(current.analytics_categories)}"
        )
    if result.paths:
        _report(f"  Đường đi: {' → '.join(item.name for item in result.paths[0].nodes)}")
    for source in result.citations:
        _report(f"  [{source.index}] {source.sentence} ({source.url})")
    issues = _score(case, result, trace, request)
    assert not issues, "\n".join(issues)
