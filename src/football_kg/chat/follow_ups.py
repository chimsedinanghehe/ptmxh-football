"""Gợi ý câu hỏi tiếp theo, viết tất định từ kế hoạch câu hỏi vừa trả lời.

Ba gợi ý lấy từ ba nhóm để không lặp một kiểu: đào sâu thực thể đang hỏi (quan hệ, so sánh),
đi tiếp sang thực thể vừa xuất hiện trong câu trả lời, và hồ sơ / chỉ số mạng. Trong mỗi nhóm,
khía cạnh và cách hỏi xoay theo câu hỏi (cùng câu hỏi luôn cho cùng gợi ý). Chỉ dùng mẫu trong
``messages.FOLLOW_UPS``, chỉ gợi ý hồ sơ thực thể thật sự có, bỏ điều vừa hỏi hoặc đã hỏi trước.
"""

from __future__ import annotations

import zlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from football_kg.api.schemas import ChatStateEntity, EntityProfile, EntitySummary
from football_kg.chat import messages
from football_kg.chat.entity_resolution import normalize
from football_kg.chat.question_plan import QuestionPlan


LIMIT = 3
PROFILE_FACETS = {
    "Person": ("birth_date", "birth_place", "positions", "height_cm"),
    "Club": ("founded", "ground", "capacity", "nicknames"),
}


@dataclass(frozen=True)
class Candidate:
    facet: str
    names: tuple[tuple[str, str], ...]

    def variants(self) -> list[str]:
        return [text.format(**dict(self.names)) for text in messages.FOLLOW_UPS[self.facet]]


def _one(facet: str, entity: EntitySummary) -> Candidate:
    return Candidate(facet, (("name", entity.name),))


def _pair(facet: str, a: EntitySummary, b: EntitySummary) -> Candidate:
    return Candidate(facet, (("a", a.name), ("b", b.name)))


def asked_facets(plan: QuestionPlan) -> set[str]:
    asked = set(plan.profile_facts)
    if "PLAYED_FOR" in plan.relation_types:
        asked |= {"played_for", "club_players"}
    if "TRANSFERRED_TO" in plan.relation_types:
        asked.add("transferred")
    if "MANAGED_CLUB" in plan.relation_types:
        asked |= {"managed", "club_managers"}
    metrics = {plan.metric_comparison, plan.metric_query.metric if plan.metric_query else None}
    if "pagerank" in metrics:
        asked |= {"pagerank", "compare_pagerank"}
    if "degree" in metrics:
        asked.add("degree")
    if len(plan.entities) == 2:
        if plan.semantic_intent == "relationship":
            asked.add("relationship")
        if plan.count_relation:
            asked.add("compare_clubs")
    return asked


def _relation_facets(entity: EntitySummary) -> list[str]:
    if entity.entity_type == "Club":
        return ["club_players", "club_managers"]
    facets = []
    if "player" in entity.roles:
        facets += ["played_for", "transferred"]
    if "coach" in entity.roles:
        facets.append("managed")
    return facets


def _deepen(subjects: list[EntitySummary]) -> list[Candidate]:
    candidates = [_one(facet, item) for item in subjects for facet in _relation_facets(item)]
    if len(subjects) == 2:
        a, b = subjects
        if a.entity_type == b.entity_type:
            candidates.append(_pair("compare_pagerank", a, b))
        if a.entity_type == b.entity_type == "Club":
            candidates.append(_pair("shared_players", a, b))
        elif "player" in a.roles and "player" in b.roles:
            candidates.append(_pair("compare_clubs", a, b))
    return candidates


def _move_on(subjects: list[EntitySummary], shown: list[EntitySummary]) -> list[Candidate]:
    if len(subjects) == 2:
        return [_pair("relationship", *subjects)]
    candidates = []
    for result in shown:
        if len(subjects) == 1:
            candidates.append(_pair("relationship", subjects[0], result))
        candidates += [_one(facet, result) for facet in _relation_facets(result)[:1]]
    return candidates


def _profile(subjects: list[EntitySummary], profiles: Mapping[str, EntityProfile]) -> list[Candidate]:
    candidates = []
    for item in subjects:
        profile = profiles.get(item.entity_id)
        stated = [fact for fact in PROFILE_FACETS.get(item.entity_type, ())
                  if profile is not None and getattr(profile, fact)]
        candidates += [_one(facet, item) for facet in [*stated, "pagerank", "degree"]]
    return candidates


def follow_ups(
    plan: QuestionPlan,
    question: str,
    earlier_questions: Sequence[str],
    results: Sequence[ChatStateEntity],
    known: Mapping[str, EntitySummary],
    profiles: Mapping[str, EntityProfile],
) -> list[str]:
    """Tối đa ``LIMIT`` câu hỏi; rỗng khi lượt này đang hỏi lại người dùng.

    ``known``: thực thể theo id, để biết loại của các kết quả vừa liệt kê.
    """
    if plan.clarification or plan.metric_clarification or plan.missing_mention:
        return []
    subjects = [item.summary for item in plan.entities]
    subject_ids = {item.entity_id for item in subjects}
    shown = [known[item.entity_id] for item in results[:5]
             if item.entity_id in known and item.entity_id not in subject_ids]
    asked = asked_facets(plan)
    done = {normalize(text) for text in [question, *earlier_questions]}

    def fresh(candidate: Candidate) -> bool:
        return candidate.facet not in asked and not any(normalize(v) in done for v in candidate.variants())

    groups = [
        [item for item in group if fresh(item)]
        for group in (_deepen(subjects), _move_on(subjects, shown), _profile(subjects, profiles))
    ]
    seed = zlib.crc32(normalize(question).encode())
    # Mỗi nhóm bắt đầu ở một vị trí xoay theo câu hỏi; lấy lần lượt từng nhóm một mục.
    queues = [group[seed % len(group):] + group[:seed % len(group)] for group in groups if group]
    chosen: list[str] = []
    while queues and len(chosen) < LIMIT:
        for queue in list(queues):
            if not queue:
                queues.remove(queue)
                continue
            candidate = queue.pop(0)
            variants = candidate.variants()
            text = variants[((seed >> 8) + len(chosen)) % len(variants)]
            if text not in chosen and len(chosen) < LIMIT:
                chosen.append(text)
    return chosen
