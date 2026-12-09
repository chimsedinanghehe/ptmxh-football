from __future__ import annotations

import re
from typing import TYPE_CHECKING

from football_kg.chat import messages
from football_kg.chat.entity_resolution import (
    EntityNameIndex,
    NameMatch,
    _rule_name_matches,
    contains_phrase,
    normalize,
)
from football_kg.chat.question_terms import _relation_types_for_question

if TYPE_CHECKING:
    from football_kg.api.schemas import ChatTurn
    from football_kg.chat.neo4j_repository import RetrievedEntity
    from football_kg.chat.question_plan import QuestionPlan
    from football_kg.config import ChatRetrievalSection


PERSON_REFERENCE = re.compile(r"\b(?:anh ay|ong ay|cau ay|nguoi do)\b")


def _conversation_matches(
    matches: list[NameMatch],
    words: list[str],
    index: EntityNameIndex,
    settings: ChatRetrievalSection,
    history: list[ChatTurn],
    plan: QuestionPlan,
) -> list[NameMatch]:
    if not history:
        return matches
    text = " ".join(words)
    prior = []
    earlier = ""
    for turn in reversed(history):
        if turn.role == "user":
            found = _rule_name_matches(turn.content, index, settings, fuzzy=False)
            if found or not earlier:
                earlier = turn.content
                prior = found
            if found:
                break
    remembered = [match for match in prior if len(match.candidates) == 1]

    keep_relation = bool(re.search(
        r"\b(?:the con|vay con|minh hoi .+ co|bo moc|doi moc|chi ke|trong (?:so|nhung doi) do|cu the ai|quay lai cau do)\b",
        text,
    ))
    if keep_relation and not (plan.relation_types or plan.analytics_categories):
        plan.relation_types = _relation_types_for_question(earlier, settings)
    if "bao nhieu nguoi" in text and "quan he do" in text and any(
        contains_phrase(normalize(turn.content), "quan he dong doi") for turn in history if turn.role == "user"
    ):
        plan.teammate_counts = True
        plan.analytics_categories.add("relation_counts")

    kept = []
    for match in matches:
        before = words[max(0, match.start - 4):match.start]
        if before[-1:] == ["bo"] or before[-3:] == ["khong", "di", "qua"]:
            plan.excluded_ids.update(item.summary.entity_id for item in match.candidates)
        else:
            kept.append(match)
    matches = kept
    if plan.excluded_ids and not (plan.relation_types or plan.analytics_categories):
        plan.relation_types = _relation_types_for_question(earlier, settings)

    people = [match for match in remembered if match.candidates[0].summary.entity_type == "Person"]
    clubs = [match for match in remembered if match.candidates[0].summary.entity_type == "Club"]
    prior_answer = next((turn.content for turn in reversed(history) if turn.role == "assistant"), "")
    if contains_phrase(text, "trong so do") and plan.relation_types == {"TEAMMATE_OF"}:
        plan.allowed_neighbors = {
            match.candidates[0].summary.entity_id
            for match in _rule_name_matches(prior_answer, index, settings, fuzzy=False)
            if len(match.candidates) == 1 and match.candidates[0].summary.entity_type == "Person"
        }
    source_reference = re.search(r"\bnguon so ([1-9]\d*)\b", text)
    if source_reference:
        number = int(source_reference[1])
        previous_end = 0
        for marker in re.finditer(r"\[([\d,\s]+)\]", prior_answer):
            citation_numbers = {int(value) for value in re.findall(r"\d+", marker[1])}
            if number in citation_numbers:
                source_matches = _rule_name_matches(
                    prior_answer[previous_end:marker.start()], index, settings, fuzzy=False,
                )
                source_clubs = [
                    match for match in source_matches
                    if len(match.candidates) == 1 and match.candidates[0].summary.entity_type == "Club"
                ]
                if len(source_clubs) == 1 and len(people) == 1:
                    target = source_clubs[0]
                    plan.history_source = (number, target.candidates[0].summary.name)
                    plan.relation_types = _relation_types_for_question(earlier, settings)
                    return [*people, target]
            previous_end = marker.end()
        plan.response_note = messages.ASK_WHICH_SOURCE
        return matches
    if "cap nhat den khi nao" in text and "doi hien tai" in text:
        plan.snapshot_date_requested = True
        if not matches and len(people) == 1:
            matches.extend(people)
    club_reference = bool(re.search(r"\b(?:doi do|doi bong do|clb do|o do)\b", text))
    if PERSON_REFERENCE.search(text):
        referenced_people = []
        for turn in reversed(history):
            if turn.role != "user":
                continue
            referenced_people = [
                match for match in _rule_name_matches(turn.content, index, settings, fuzzy=False)
                if all(item.summary.entity_type == "Person" for item in match.candidates)
            ]
            if referenced_people:
                break
        if not referenced_people:
            # "Ai có PageRank cao nhất?" → "Julio Enciso" → "anh ấy": người duy nhất trong câu trả lời.
            answered = [
                match for match in _rule_name_matches(prior_answer, index, settings, fuzzy=False)
                if all(item.summary.entity_type == "Person" for item in match.candidates)
            ]
            referenced_people = answered if len(answered) == 1 else []
        if len(referenced_people) > 1:
            plan.response_note = messages.ASK_WHICH_PERSON
            return matches
        matches.extend(referenced_people)
    if club_reference:
        if len(clubs) > 1:
            plan.response_note = messages.ASK_WHICH_CLUB
            return matches
        matches.extend(clubs)
    ordinal = re.search(r"\bnguoi thu (nhat|hai|ba)\b", text)
    if ordinal:
        number = {"nhat": 0, "hai": 1, "ba": 2}[ordinal[1]]
        if len(people) > number:
            matches.append(people[number])
    team_ordinal = re.search(r"\bdoi so ([1-9])\b", text)
    if team_ordinal:
        items = re.split(r"(?:^|\s)\d{1,2}[.)]\s+", prior_answer)
        number = int(team_ordinal[1])
        if len(items) > number:
            teams = _rule_name_matches(items[number], index, settings, fuzzy=False)
            if len(teams) == 1 and len(teams[0].candidates) == 1:
                matches.extend(teams)
    mentions_group = bool(re.search(r"\b(?:ca hai|ho co|trong so do|cu the ai|khong di qua)\b", text))
    if mentions_group and not (plan.relation_types or plan.analytics_categories):
        plan.relation_types = _relation_types_for_question(earlier, settings)
    inherit_all = (not matches and keep_relation) or bool(plan.excluded_ids) or mentions_group
    if inherit_all:
        matches.extend(remembered)
    if "doi co nhieu ket noi hon" in text and "pagerank" in plan.analytics_categories:
        with_degree = [item for item in clubs if item.candidates[0].metrics.get("degree") is not None]
        scores = [candidate.candidates[0].metrics["degree"] for candidate in with_degree]
        if len(scores) > 1 and scores.count(max(scores)) == 1:
            matches = [with_degree[scores.index(max(scores))]]
            plan.analytics_categories = {"pagerank"}
    return matches


def _recent_user_person_pair(
    history: list[ChatTurn],
    index: EntityNameIndex,
    settings: ChatRetrievalSection,
    selections: dict[str, str],
) -> list[RetrievedEntity]:
    people: dict[str, RetrievedEntity] = {}
    for turn in reversed(history):
        if turn.role != "user":
            continue
        text = normalize(turn.content)
        for match in _rule_name_matches(turn.content, index, settings, fuzzy=False):
            if len(match.candidates) == 1 and match.candidates[0].summary.entity_type == "Person":
                item = match.candidates[0]
                people.setdefault(item.summary.entity_id, item)
        for mention, identifier in selections.items():
            if identifier in people or not contains_phrase(text, mention):
                continue
            candidates = index.exact_names(mention, settings.entity_aliases) or index.close_names(mention)
            for item in candidates[:settings.entity_limit]:
                if item.summary.entity_id == identifier and item.summary.entity_type == "Person":
                    people[identifier] = item
                    break
        if len(people) >= 2:
            return list(reversed(people.values())) if len(people) == 2 else []
    return []
