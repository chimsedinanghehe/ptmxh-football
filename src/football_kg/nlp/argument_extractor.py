from dataclasses import dataclass

from football_kg.nlp.entity_linker import LinkedSpan
from football_kg.nlp.matcher_rules import RuleMatch


@dataclass(frozen=True)
class Arguments:
    source: LinkedSpan
    target: LinkedSpan
    context_club: LinkedSpan | None = None
    context_person: LinkedSpan | None = None


_GENERIC_PERSON_NAMES = {
    "coach",
    "country",
    "director of football",
    "fifa",
    "general manager",
    "goalkeeper",
    "italian",
    "italy",
    "league",
    "manager",
    "portuguese",
    "qualifying",
    "referee",
    "substitute",
    "video assistant referee",
}


def _prefer_resolved_over_generic(entities: list[LinkedSpan]) -> list[LinkedSpan]:
    preferred = [
        entity
        for entity in entities
        if entity.verification_status == "accepted"
        or entity.name.casefold() not in _GENERIC_PERSON_NAMES
    ]
    return preferred or entities


def extract_arguments(
    match: RuleMatch,
    entities: list[LinkedSpan],
    page_subject: LinkedSpan | None = None,
    page_club: LinkedSpan | None = None,
) -> Arguments | None:
    before = [entity for entity in entities if entity.end <= match.start]
    after = [entity for entity in entities if entity.start >= match.end]
    people_before = [entity for entity in before if entity.entity_type == "Person"]
    people_after = [entity for entity in after if entity.entity_type == "Person"]
    if match.relation == "TACTICALLY_INFLUENCED_BY":
        people_before = _prefer_resolved_over_generic(people_before)
        people_after = _prefer_resolved_over_generic(people_after)
    clubs_before = [entity for entity in before if entity.entity_type == "Club"]
    clubs_after = [entity for entity in after if entity.entity_type == "Club"]
    named_people_before = [
        entity
        for entity in people_before
        if not page_subject or entity.entity_id != page_subject.entity_id
    ]

    if (
        match.relation == "TRANSFERRED_TO"
        and "announced_signing" in match.rule_id
        and page_subject
        and "player" in page_subject.roles
        and clubs_before
    ):
        return Arguments(page_subject, clubs_before[-1])
    if match.relation in {"PLAYED_FOR", "MANAGED_CLUB", "LOANED_TO", "TRANSFERRED_TO"}:
        if people_before and clubs_after:
            return Arguments(people_before[-1], clubs_after[0])
    elif match.relation == "BROKERED_TRANSFER":
        agents_before = [entity for entity in people_before if "agent" in entity.roles]
        agents_after = [entity for entity in people_after if "agent" in entity.roles]
        players_before = [entity for entity in people_before if "player" in entity.roles]
        players_after = [entity for entity in people_after if "player" in entity.roles]
        clubs = [*clubs_before, *clubs_after]
        if (
            ("by_agent" in match.rule_id or "brokered_by" in match.rule_id)
            and agents_after
            and players_before
            and clubs
        ):
            return Arguments(agents_after[0], players_before[-1], clubs[-1])
        if agents_before and players_after and clubs:
            return Arguments(agents_before[-1], players_after[0], clubs[-1])
    elif match.relation == "REPRESENTED_BY":
        agents_before = [entity for entity in people_before if "agent" in entity.roles]
        agents_after = [entity for entity in people_after if "agent" in entity.roles]
        clients_before = [
            entity
            for entity in people_before
            if set(entity.roles).intersection({"player", "coach"})
        ]
        clients_after = [
            entity for entity in people_after if set(entity.roles).intersection({"player", "coach"})
        ]
        if (
            ("agent_subject" in match.rule_id or "agent_clients" in match.rule_id)
            and agents_before
            and clients_after
        ):
            return Arguments(clients_after[0], agents_before[-1])
        if clients_before and agents_after:
            return Arguments(clients_before[-1], agents_after[0])
    elif match.relation == "ASSISTANT_TO" and "passive" in match.rule_id:
        if people_before and people_after:
            return Arguments(people_after[0], people_before[-1])
    elif match.relation == "ASSISTANT_TO" and "as_possessive" in match.rule_id:
        # "X appointed Y as his assistant": Y is the assistant and X is the
        # supervisor. Biography context supplies X when it is written as a pronoun.
        synthetic_subject = bool(page_subject and page_subject.start == page_subject.end)
        named_before = [
            entity
            for entity in people_before
            if not synthetic_subject or entity.entity_id != page_subject.entity_id
        ]
        if named_before and page_subject and page_subject.start == page_subject.end:
            return Arguments(named_before[-1], page_subject)
        if len(named_before) >= 2:
            return Arguments(named_before[-1], named_before[-2])
    elif match.relation == "ASSISTANT_TO" and "becoming_possessive" in match.rule_id:
        # "Peter rejoined Clough, becoming his assistant": the subject occurs
        # before the possessive target.
        synthetic_subject = bool(page_subject and page_subject.start == page_subject.end)
        named_before = [
            entity
            for entity in people_before
            if not synthetic_subject or entity.entity_id != page_subject.entity_id
        ]
        if len(named_before) >= 2:
            return Arguments(named_before[-2], named_before[-1])
        if page_subject and page_subject.start == page_subject.end and named_before:
            return Arguments(page_subject, named_before[-1])
    elif match.relation == "CONFLICTED_WITH" and match.rule_id == "violent_pronoun_target_v2":
        if page_subject and named_people_before:
            return Arguments(named_people_before[-1], page_subject)
    elif match.relation == "CONFLICTED_WITH" and match.rule_id in {
        "coordinated_fell_out_v2",
        "coordinated_dispute_v2",
    }:
        if len(named_people_before) >= 2:
            return Arguments(named_people_before[-2], named_people_before[-1])
    elif match.relation == "CONFLICTED_WITH" and match.rule_id == "page_subject_self_between_v1":
        if page_subject and people_after:
            return Arguments(page_subject, people_after[0])
    elif (
        match.relation == "CONFLICTED_WITH" and match.rule_id == "page_subject_physical_assault_v1"
    ):
        if page_subject and people_after:
            return Arguments(page_subject, people_after[0])
    elif match.relation == "CONFLICTED_WITH" and "between" in match.rule_id:
        # The first party must immediately follow "between". This prevents a
        # later pair of names in the same sentence from being mistaken for the
        # parties to an unnamed club/organisation dispute.
        if len(people_after) >= 2 and people_after[0].start - match.end <= 2:
            return Arguments(people_after[0], people_after[1])
    elif (
        match.relation == "TACTICALLY_INFLUENCED_BY"
        and match.rule_id == "page_source_targets_after_list_v1"
    ):
        if page_subject and people_after:
            return Arguments(page_subject, people_after[0])
    elif (
        match.relation == "TACTICALLY_INFLUENCED_BY"
        and match.rule_id == "sources_after_page_target_v1"
    ):
        if page_subject and people_after:
            return Arguments(people_after[0], page_subject)
    elif (
        match.relation == "TACTICALLY_INFLUENCED_BY"
        and match.rule_id == "sources_before_page_target_v1"
    ):
        if page_subject and named_people_before:
            return Arguments(named_people_before[-1], page_subject)
    elif (
        match.relation == "TACTICALLY_INFLUENCED_BY"
        and match.rule_id == "page_source_target_before_v1"
    ):
        if page_subject and named_people_before:
            return Arguments(page_subject, named_people_before[-1])
    elif (
        match.relation == "TACTICALLY_INFLUENCED_BY"
        and match.rule_id == "page_target_source_before_v1"
    ):
        if page_subject and named_people_before:
            return Arguments(named_people_before[-1], page_subject)
    elif match.relation in {
        "ASSISTANT_TO",
        "TACTICALLY_INFLUENCED_BY",
        "CONFLICTED_WITH",
    }:
        if people_before and people_after:
            return Arguments(people_before[-1], people_after[0])
    elif match.relation == "LEFT_CLUB_DUE_TO_CONFLICT":
        sources = [
            entity
            for entity in people_before
            if set(entity.roles).intersection({"player", "coach"})
        ]
        counterparts = [
            entity for entity in people_after if set(entity.roles).intersection({"player", "coach"})
        ]
        clubs = clubs_after or clubs_before or ([page_club] if page_club else [])
        if sources and counterparts and clubs:
            return Arguments(sources[-1], clubs[0], context_person=counterparts[0])
        # Club-history prose often puts the conflicted parties after the cue:
        # "After clashing with A, B agreed to leave the club." The final named
        # coach/player is the leaver; the earlier one is the counterpart.
        if clubs and len(people_after) >= 2:
            return Arguments(
                people_after[-1],
                clubs[0],
                context_person=people_after[0],
            )
    return None
