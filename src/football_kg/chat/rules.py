"""Luật tất định cho vài dạng câu mà model nhỏ hay hiểu sai, trả về chính ``PlannerOutput``.

Khác ``fast_path`` (trả thẳng ``QuestionPlan``), output ở đây đi qua cùng ``bind()`` như output
của LLM, nên tên vẫn được phân giải/hỏi lại như thường và lượt sau vẫn thấy truy vấn trong state.
Luật chỉ khớp khi câu đủ rõ; mọi câu khác đi qua planner.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import ValidationError

from football_kg.api.schemas import ChatState
from football_kg.chat.binding import CONNECTION_WORDS, NUMBER_WORDS, asked_relations
from football_kg.chat.entity_resolution import (
    EntityNameIndex,
    _rule_name_matches,
    contains_phrase,
    normalize,
)
from football_kg.chat.query_spec import PlannerOutput
from football_kg.config import ChatRetrievalSection


Rule = tuple[str, dict[str, Any]]

IDENTITY = re.compile(
    r"^(?:(?:clb|doi|cau lac bo) )?(.+?) (?:la gi|la ai|la clb nao|la doi nao|la cau lac bo nao|"
    r"la doi bong nao)(?: vay| the| a| nhi)?$"
)
# Câu hỏi hồ sơ infobox: cụm hỏi → trường Entity. Phần còn lại của câu (bỏ cụm hỏi và từ đệm)
# phải đúng là tên một thực thể; không thì để planner xử lý.
PROFILE_ASKS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(rf"\b(?:{pattern})\b"), fact)
    for pattern, fact in (
        (r"bao nhieu tuoi|may tuoi", "age"),
        (r"sinh (?:nam|ngay|thang) (?:nao|bao nhieu|may)|sinh (?:khi|luc) nao|sinh bao gio"
         r"|ngay sinh|nam sinh", "birth_date"),
        (r"sinh (?:o|tai) dau|noi sinh|que (?:quan )?(?:o )?dau|que quan", "birth_place"),
        (r"(?:mat|qua doi|tu tran) (?:nam|ngay|khi|luc) nao|(?:mat|qua doi) bao gio|ngay mat"
         r"|nam mat", "death_date"),
        (r"(?:mat|qua doi) (?:o|tai) dau|noi mat", "death_place"),
        (r"cao bao nhieu(?: met| cm)?|chieu cao", "height_cm"),
        (r"(?:da|choi) (?:o )?vi tri (?:gi|nao)|vi tri (?:thi dau )?(?:gi|nao)", "positions"),
        (r"ten day du|ten that|ten khai sinh", "full_name"),
        (r"(?:duoc )?thanh lap (?:nam|khi|luc) nao|(?:duoc )?thanh lap bao gio|nam thanh lap",
         "founded"),
        (r"suc chua|chua (?:duoc )?bao nhieu(?: nguoi| cho)?", "capacity"),
        (r"san (?:nha|van dong)(?: (?:la|o) (?:gi|nao|dau))?", "ground"),
        (r"biet danh", "nicknames"),
    )
)
# Chỉ từ đệm của chính câu hỏi hồ sơ. "và", "với", "CLB nào" còn lại nghĩa là câu hỏi thêm điều
# khác, nên phần còn lại không còn là một tên và luật nhường cho planner.
PROFILE_FILLER = frozenset("cua la gi nao the vay a nhi ha thi con".split())
NAME_PREFIXES = ("cau lac bo", "clb", "doi bong", "doi", "cau thu", "hlv", "ong", "anh")
COMPARISON = re.compile(r"^(?:giua )?(.+?) (?:va|voi) (.+?) (?:thi )?ai (.+)$")
CORRECTIONS = (
    re.compile(r"^(?:(?:khong|ko) phai (?P<old>.+?) ma la )(?P<new>.+)$"),
    re.compile(r"^(?P<new>.+?) (?:co ma|moi dung|moi phai)$"),
    re.compile(r"^y (?:toi|minh) la (?P<new>.+)$"),
)
# Từ đệm trong câu chỉ đổi số lượng ("cho mình xem top 10 đi"): không mang tiêu chí mới.
# Không gồm từ chỉ loại nút hay thứ tự: "top 10 người", "đội thứ 2" là yêu cầu khác.
LIMIT_FILLER = frozenset(
    "cho toi minh xem lay hien thi sao di nhe thoi duoc khong con vay the ban danh sach dau tien "
    "ket qua hang dong muc a oi nua ra ke ten liet".split()
)
# Điều kiện mà luật xếp hạng/so sánh chưa mang theo được: năm, mùa, ngưỡng số lượng.
EXTRA_CONDITION = re.compile(
    r"\b(?:(?:18|19|20)\d{2}|mua|tu|den|truoc|sau|tren|duoi|tru|ngoai|khong tinh|bo qua)\b"
    rf"|\b(?:it|nhieu) nhat (?:\d|{'|'.join(NUMBER_WORDS)})\b"
)
CLUB_WORDS = ("clb", "cau lac bo", "doi bong", "doi")
PERSON_WORDS = ("cau thu", "nguoi", "hlv", "huan luyen vien", "ai")
# Truy vấn aggregate chỉ lọc theo loại nút: "HLV" hay "cầu thủ" chỉ đúng khi chính quan hệ đã
# hàm ý vai trò đó (cầu thủ mới được chuyển nhượng/cho mượn).
ROLE_WORDS = ("hlv", "huan luyen vien", "cau thu")
PLAYER_RELATIONS = frozenset({"played_for", "transferred", "loaned", "teammate"})
# Phần sau "ai" trong câu so sánh chỉ được chứa quan hệ và các từ này; còn gì khác là điều kiện
# luật chưa mang theo được.
COMPARISON_FILLER = frozenset(
    "duoc bi co so lan nhieu it hon vay the nhi a ha clb doi cau lac bo hay".split()
)


def rule_output(
    message: str, state: ChatState | None, index: EntityNameIndex, settings: ChatRetrievalSection,
) -> PlannerOutput | None:
    question = normalize(message)
    for rule in (_limit_only, _name_correction):
        if found := rule(question, state, index, settings):
            return _validated(found)
    for rule in (_profile, _identity, _relation_comparison, _relation_ranking):
        if found := rule(question, index, settings):
            return _validated(found)
    return None


def _validated(found: Rule) -> PlannerOutput | None:
    turn, query = found
    try:
        return PlannerOutput.model_validate({"turn": turn, "query": query})
    except ValidationError:
        return None


def _limit_only(
    question: str, state: ChatState | None, index: EntityNameIndex, settings: ChatRetrievalSection,
) -> Rule | None:
    """"top 10" sau một bảng xếp hạng vừa hiện: giữ nguyên truy vấn, chỉ đổi số dòng."""
    previous = state.query if state and state.results else None
    if not previous or not (
        previous.get("op") == "aggregate"
        or (previous.get("op") == "metric" and previous.get("mode") == "rank")
    ):
        return None
    rest, kind = _strip_node_words(question)
    if kind is not None and kind != previous.get("node_type"):
        return None  # "còn top 10 người?" sau bảng CLB: đổi loại nút, để planner xử lý
    words = [word for word in rest.split() if word not in LIMIT_FILLER and word != "top"]
    if len(words) != 1 or (limit := _number(words[0])) is None:
        return None
    return "follow_up", {**previous, "limit": limit}


def _name_correction(
    question: str, state: ChatState | None, index: EntityNameIndex, settings: ChatRetrievalSection,
) -> Rule | None:
    """"X cơ mà": giữ câu hỏi đang dở, chỉ thay tên người dùng vừa sửa."""
    match = next((found for pattern in CORRECTIONS if (found := pattern.match(question))), None)
    previous = state.query if state else None
    names = previous.get("entities") if match and previous else None
    if not isinstance(names, list) or not names or not all(isinstance(name, str) for name in names):
        return None
    name, wrong = match.group("new"), match.groupdict().get("old")
    if not _known(name, index, settings):
        return None
    # "Không phải X mà là Y": X chỉ ra tên cần thay; "Y cơ mà": tên cũ có chung một từ với Y.
    hint = wrong or name
    overlapping = [
        position for position, old in enumerate(names) if _shares_word(normalize(old), hint, settings)
    ]
    if len(overlapping) == 1:
        position = overlapping[0]
    elif len(names) == 1 and not wrong:
        position = 0
    else:
        return None
    # Tên không bị sửa giữ đúng người đã chọn ở lượt trước (state ghi tên đầy đủ đã phân giải),
    # để tên mới viết trong câu không kéo cả "Ronaldo" còn lại sang cùng một người.
    resolved = [item.name for item in state.entities] if len(state.entities) == len(names) else names
    names = [name if spot == position else resolved[spot] for spot in range(len(names))]
    return "follow_up", {**previous, "entities": names}


def _profile(question: str, index: EntityNameIndex, settings: ChatRetrievalSection) -> Rule | None:
    """"Kane sinh năm nào, cao bao nhiêu?", "sân nhà của Celtic": hồ sơ infobox của một thực thể."""
    facts, rest = [], question
    for pattern, fact in PROFILE_ASKS:
        if pattern.search(rest):
            facts.append(fact)
            rest = pattern.sub(" ", rest)
    name = " ".join(word for word in rest.split() if word not in PROFILE_FILLER)
    for prefix in NAME_PREFIXES:
        if name.startswith(f"{prefix} "):
            name = name[len(prefix) + 1:]
            break
    if not facts or not name or not _known(name, index, settings):
        return None
    return "new", {"op": "profile", "entities": [name], "facts": list(dict.fromkeys(facts))}


def _identity(question: str, index: EntityNameIndex, settings: ChatRetrievalSection) -> Rule | None:
    """"MU là gì?", "Manchester United là CLB nào?": giới thiệu thực thể bằng các quan hệ của nó."""
    match = IDENTITY.match(question)
    if not match or not index.exact_names(match.group(1), settings.entity_aliases, allow_fragments=True):
        return None
    return "new", {"op": "relations", "entities": [match.group(1)], "relation": "any"}


def _relation_comparison(
    question: str, index: EntityNameIndex, settings: ChatRetrievalSection,
) -> Rule | None:
    """"A và B ai được cho mượn nhiều hơn": đếm quan hệ đó cho đúng hai người."""
    match = COMPARISON.match(question)
    if not match or not re.search(r"\b(?:nhieu|it) hon\b", match.group(3)):
        return None
    first, second, rest = match.groups()
    if EXTRA_CONDITION.search(question):
        return None  # "từ 2015 đến 2020", "không tính Juventus": để planner điền điều kiện
    relations = asked_relations(rest, settings)
    if relations and any(word not in COMPARISON_FILLER for word in _without_relation_terms(rest, settings).split()):
        return None
    if len(relations) != 1 or not all(_known(name, index, settings) for name in (first, second)):
        return None
    return "new", {
        "op": "relations", "entities": [first, second], "relation": relations[0], "answer": "how_many",
    }


def _relation_ranking(
    question: str, index: EntityNameIndex, settings: ChatRetrievalSection,
) -> Rule | None:
    """"Top 10 đội có chuyển nhượng nhiều nhất": xếp hạng toàn đồ thị theo đúng quan hệ được nêu."""
    descending = contains_phrase(question, "nhieu nhat")
    if not (descending or contains_phrase(question, "it nhat")):
        return None
    if EXTRA_CONDITION.search(question) or any(contains_phrase(question, word) for word in CONNECTION_WORDS):
        return None
    relations = asked_relations(question, settings)
    if len(relations) != 1 or _rule_name_matches(question, index, settings, fuzzy=False):
        return None
    # Bỏ chính cụm từ quan hệ trước khi tìm loại nút: "đồng đội" không phải "đội".
    rest = _without_relation_terms(question, settings)
    _, kind = _strip_node_words(rest)
    if kind not in {"Club", "Person"}:
        return None
    role = any(contains_phrase(rest, word) for word in ROLE_WORDS)
    if kind == "Person" and role and (
        relations[0] not in PLAYER_RELATIONS or not contains_phrase(rest, "cau thu")
    ):
        return None  # "Top 3 HLV có mâu thuẫn nhiều nhất": aggregate không lọc được vai trò
    query: dict[str, Any] = {
        "op": "aggregate", "relation": relations[0], "node_type": kind, "descending": descending,
    }
    if limit := _stated_limit(rest):
        query["limit"] = limit
    return "new", query


def _without_relation_terms(text: str, settings: ChatRetrievalSection) -> str:
    rest = f" {text} "
    for intent in settings.relation_intents.values():
        for term in intent.terms:
            rest = rest.replace(f" {normalize(term)} ", " ")
    return " ".join(rest.split())


def _strip_node_words(question: str) -> tuple[str, str | None]:
    """Bỏ từ chỉ loại nút; trả loại được nêu ("Club"/"Person"), "mixed" nếu nêu cả hai."""
    rest, kinds = question, set()
    for kind, words in (("Club", CLUB_WORDS), ("Person", PERSON_WORDS)):
        for word in words:
            if contains_phrase(rest, word):
                kinds.add(kind)
                rest = " ".join(f" {rest} ".replace(f" {word} ", " ").split())
    return rest, (kinds.pop() if len(kinds) == 1 else "mixed" if kinds else None)


def _stated_limit(question: str) -> int | None:
    words = question.split()
    for position, word in enumerate(words):
        if word == "top" and position + 1 < len(words):
            return _number(words[position + 1])
    nouns = {word for phrase in CLUB_WORDS + PERSON_WORDS for word in phrase.split()}
    for position, word in enumerate(words[:-1]):
        if words[position + 1] in nouns and (number := _number(word)) is not None:
            return number
    return None


def _number(word: str) -> int | None:
    if word.isdigit():
        return int(word)
    return NUMBER_WORDS.index(word) + 1 if word in NUMBER_WORDS else None


def _known(name: str, index: EntityNameIndex, settings: ChatRetrievalSection) -> bool:
    return bool(
        index.exact_names(name, settings.entity_aliases, allow_fragments=True)
        or index.fragments.get(name)
        or index.close_names(name)
    )


def _shares_word(old: str, new: str, settings: ChatRetrievalSection) -> bool:
    ignore = {normalize(term) for term in settings.stopwords}
    words = {word for word in old.split() if len(word) >= 3 and word not in ignore}
    return any(word in words for word in new.split())
