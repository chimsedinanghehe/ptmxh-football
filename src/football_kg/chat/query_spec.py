"""Truy vấn có kiểu mà planner LLM trả về: nguồn sự thật duy nhất về ý định của một lượt.

JSON schema gửi cho model (constrained decoding) được sinh từ chính các lớp ở đây, nên
model không thể trả về phép toán, quan hệ hay giá trị enum ngoài danh sách. Ngữ nghĩa
(chọn phép toán nào, thực thể nào) là việc của model; code chỉ kiểm tra và thực thi.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


Relation = Literal[
    "played_for", "managed", "teammate", "transferred", "loaned", "coached",
    "conflict", "assistant", "influenced", "agent", "any",
]
# Cạnh đầu tiên là cạnh chính: aggregate chỉ đếm cạnh này. Liệt kê quan hệ dùng cả tuple
# (giữ nguyên ý nghĩa của các intent cũ: "chơi cho" gồm cả cho mượn).
RELATION_EDGES: dict[str, tuple[str, ...]] = {
    "played_for": ("PLAYED_FOR", "LOANED_TO"),
    "managed": ("MANAGED_CLUB",),
    "teammate": ("TEAMMATE_OF",),
    "transferred": ("TRANSFERRED_TO", "LOANED_TO"),
    "loaned": ("LOANED_TO",),
    "coached": ("COACHED_PLAYER",),
    "conflict": ("CONFLICTED_WITH",),
    "assistant": ("ASSISTANT_TO",),
    "influenced": ("TACTICALLY_INFLUENCED_BY",),
    "agent": ("REPRESENTED_BY", "BROKERED_TRANSFER"),
    "any": (),
}
RELATION_HELP = {
    "played_for": "person -> club they played for (đá cho, khoác áo, đầu quân, gia nhập; includes loans)",
    "managed": "manager -> CLUB they managed (dẫn dắt/huấn luyện/làm HLV/coach/cầm quân một ĐỘI)",
    "teammate": "player <-> player who played alongside (đồng đội, sát cánh, chơi cùng)",
    "transferred": "player -> club they moved to by transfer (chuyển đến, gia nhập theo chuyển nhượng); the selling club is not stored",
    "loaned": "player -> club they were loaned to (cho mượn)",
    "coached": "manager -> PLAYER they coached (học trò, huấn luyện cầu thủ nào, ai dẫn dắt <a player>)",
    "conflict": "person <-> person with a recorded conflict (mâu thuẫn, bất hòa, xích mích, đánh nhau)",
    "assistant": "person -> manager they assisted (trợ lý)",
    "influenced": "manager -> manager whose tactics influenced them",
    "agent": "player -> football agent who represented them, or agent who brokered a transfer",
    "any": "any relationship; for 'what is the relation / có liên quan gì' between named entities",
}

Name = Annotated[str, StringConstraints(min_length=1, max_length=120)]
# Trường model luôn phải ghi rõ, kể cả khi là giá trị mặc định: bỏ trống sẽ lặng lẽ đổi nghĩa
# câu hỏi (bỏ mất bộ lọc người dùng đã viết, đảo chiều xếp hạng), và model nhỏ dưới
# constrained decoding hay đóng object ngay sau các trường bắt buộc.
STATED = {"x-stated": True}
# Grammar của llama.cpp (Ollama) không nhận (?:) hay \d trong pattern.
Season = Annotated[str, StringConstraints(pattern=r"^(19|20)[0-9]{2}/[0-9]{2}$")]
NodeType = Literal["Person", "Club"]
TurnKind = Literal["new", "follow_up", "switch_entity", "switch_request", "topic_change"]


class _Op(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Relations(_Op):
    """Quan hệ của 1-3 thực thể có tên (có thể gồm một CLB làm ngữ cảnh)."""

    op: Literal["relations"]
    entities: list[Name] = Field(min_length=1, max_length=3)
    relation: Relation
    # Tên giá trị tự giải thích: model nhỏ chọn "count" cho cả câu liệt kê lẫn câu hỏi năm.
    # check: người dùng hỏi, khẳng định hay ngầm định một quan hệ giữa hai thực thể; code kiểm chứng.
    answer: Literal["which", "how_many", "when", "check"] = Field(default="which", json_schema_extra=STATED)
    shared: bool = Field(default=False, json_schema_extra=STATED)
    compare_tenures: Literal["overlap", "start_year"] | None = Field(default=None, json_schema_extra=STATED)
    start_year: int | None = Field(default=None, ge=1850, le=2100, json_schema_extra=STATED)
    end_year: int | None = Field(default=None, ge=1850, le=2100, json_schema_extra=STATED)
    seasons: list[Season] = Field(default_factory=list, max_length=10, json_schema_extra=STATED)
    exclude: list[Name] = Field(default_factory=list, max_length=5, json_schema_extra=STATED)
    limit: int | None = Field(default=None, ge=1, le=20, json_schema_extra=STATED)


class Aggregate(_Op):
    """Xếp hạng người/CLB theo số cạnh của một loại quan hệ."""

    op: Literal["aggregate"]
    relation: Relation
    node_type: NodeType
    descending: bool = True
    limit: int = Field(default=5, ge=1, le=20)


class Condition(_Op):
    relation: Relation
    target: Name


class Find(_Op):
    """Người/CLB thỏa MỌI điều kiện (tối đa 3)."""

    op: Literal["find"]
    node_type: NodeType
    conditions: list[Condition] = Field(min_length=1, max_length=3)
    limit: int = Field(default=20, ge=1, le=50)


class Path(_Op):
    op: Literal["path"]
    entities: list[Name] = Field(min_length=2, max_length=2)
    exclude: list[Name] = Field(default_factory=list, max_length=5)


class Metric(_Op):
    """PageRank / degree: giá trị, xếp hạng, so sánh, tra bậc chính xác, đảo bảng trước."""

    op: Literal["metric"]
    metric: Literal["degree", "pagerank", "unspecified"]
    mode: Literal["value", "rank", "compare", "exact", "reverse_previous"]
    entities: list[Name] = Field(default_factory=list, max_length=3)
    # "all" là lựa chọn tường minh: model nhỏ hay điền đại một loại nút khi trường để trống được.
    node_type: Literal["all", "Person", "Club"] = "all"
    players_only: bool = False
    teammates_of: Name | None = None
    descending: bool = Field(default=True, json_schema_extra=STATED)
    limit: int = Field(default=5, ge=1, le=20, json_schema_extra=STATED)
    exact_degree: int | None = Field(default=None, ge=0, le=9_999_999)


# Trùng tên trường của Entity: handler đọc thẳng các trường này từ node.
# "age": đồ thị không tính tuổi; handler nói rõ điều đó và đưa ngày sinh.
ProfileFact = Literal[
    "age", "full_name", "birth_date", "birth_place", "death_date", "death_place", "height_cm", "positions",
    "nicknames", "founded", "ground", "capacity",
]


class Profile(_Op):
    """Hồ sơ infobox của 1-3 thực thể có tên. Người: age, full_name, birth_date, birth_place,
    death_date, death_place, height_cm, positions. CLB: full_name, nicknames, founded, ground, capacity."""

    op: Literal["profile"]
    entities: list[Name] = Field(min_length=1, max_length=3)
    facts: list[ProfileFact] = Field(min_length=1, max_length=7)


class GraphStats(_Op):
    op: Literal["graph_stats"]
    topic: Literal["overview", "relation_counts", "community", "network_shape"]


class SnapshotInfo(_Op):
    op: Literal["snapshot_info"]


class Clarify(_Op):
    op: Literal["clarify"]
    reason: Literal["missing_entity", "ambiguous_person", "ambiguous_club", "missing_metric"]


class OutOfScope(_Op):
    op: Literal["out_of_scope"]
    reason: Literal["match_stats", "not_stored", "greeting", "opinion", "off_topic"]


Query = Annotated[
    Relations | Aggregate | Find | Path | Metric | Profile | GraphStats | SnapshotInfo | Clarify
    | OutOfScope,
    Field(discriminator="op"),
]


class PlannerOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    turn: TurnKind
    query: Query


def planner_json_schema() -> dict:
    schema = PlannerOutput.model_json_schema()
    for definition in schema["$defs"].values():
        stated = [name for name, field in definition["properties"].items() if field.pop("x-stated", False)]
        definition["required"] = [*definition.get("required", []), *stated]
    return schema


def query_names(query: Query) -> list[str]:
    """Mọi tên thực thể model đã viết trong truy vấn, theo thứ tự."""
    names: list[str] = list(getattr(query, "entities", []))
    if isinstance(query, Find):
        names += [condition.target for condition in query.conditions]
    if isinstance(query, Metric) and query.teammates_of:
        names.append(query.teammates_of)
    names += list(getattr(query, "exclude", []))
    return list(dict.fromkeys(names))
