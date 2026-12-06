from dataclasses import dataclass

from football_kg.nlp.entity_linker import LinkedSpan
from football_kg.nlp.matcher_rules import RuleMatch
from spacy.tokens import Doc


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
    doc: Doc | None = None,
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

    if match.relation == "TRANSFERRED_TO":
        transfer_arguments = _extract_transfer_arguments(match, entities, doc)
        if transfer_arguments is not None:
            return transfer_arguments
        # Version 2 explicitly forbids biography/page-title subject fallback.
        if bool(match.validation.get("no_page_subject_fallback", False)):
            return None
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


def _extract_transfer_arguments(
    match: RuleMatch,
    entities: list[LinkedSpan],
    doc: Doc | None,
) -> Arguments | None:
    """Resolve transfer endpoints locally, using dependencies when available."""
    people = [
        item
        for item in entities
        if item.entity_type == "Person"
        and "player" in item.roles
        and item.start != item.end
    ]
    clubs = [item for item in entities if item.entity_type == "Club"]
    before_people = [item for item in people if item.end <= match.start]
    after_people = [item for item in people if item.start >= match.end]
    before_clubs = [item for item in clubs if item.end <= match.start]
    after_clubs = [item for item in clubs if item.start >= match.end]

    if "announced_signing" in match.rule_id:
        if before_clubs and after_people:
            return Arguments(after_people[0], before_clubs[-1])
        return None

    if doc is not None and doc.has_annotation("DEP"):
        dependency_result = _dependency_transfer_arguments(
            match, doc, before_people, after_people, before_clubs, after_clubs
        )
        if dependency_result is not None:
            return dependency_result
        if bool(match.validation.get("require_grammatical_subject", False)):
            return None

    # Deterministic tokenizer fallback: require endpoints to be local to the
    # matched phrase. This avoids borrowing an earlier person or a later match
    # opponent when no dependency parser is installed.
    if before_people and after_clubs:
        source = before_people[-1]
        target = after_clubs[0]
        if match.start - source.end <= 3 and target.start - match.end <= 5:
            return Arguments(source, target)
    return None


def _dependency_transfer_arguments(
    match: RuleMatch,
    doc: Doc,
    before_people: list[LinkedSpan],
    after_people: list[LinkedSpan],
    before_clubs: list[LinkedSpan],
    after_clubs: list[LinkedSpan],
) -> Arguments | None:
    pattern = match.pattern or {}
    allowed_subject_deps = {
        str(value).replace("nsubjpass", "nsubj:pass")
        for value in pattern.get("subject_dep", [])
    }
    allowed_object_deps = {str(value) for value in pattern.get("object_dep", [])}
    if "dobj" in allowed_object_deps or "obj" in allowed_object_deps:
        allowed_object_deps.update({"dobj", "obj"})
    preps = {str(value).casefold() for value in pattern.get("preps", [])}
    trigger_lemmas = {str(value).casefold() for value in pattern.get("trigger_lemmas", [])}
    triggers = [
        token
        for token in doc
        if token.lemma_.casefold() in trigger_lemmas
        and token.pos_ in {"VERB", "AUX"}
        and max(match.start - 1, 0) <= token.i <= match.end
    ]
    if not triggers:
        return None

    def root(item: LinkedSpan):
        return doc[item.start:item.end].root

    def subject_of(item: LinkedSpan, trigger) -> bool:
        token = root(item)
        if token.dep_ in allowed_subject_deps and token.head == trigger:
            return True
        # spaCy can parse "re-signed" as re/ROOT -/punct signed/advcl.
        return (
            trigger.i >= 2
            and doc[trigger.i - 2].lower_ == "re"
            and doc[trigger.i - 1].text == "-"
            and token.head == trigger.head
            and trigger.head.i == trigger.i - 2
            and token.dep_ in allowed_subject_deps | {"compound"}
        )

    def target_of(item: LinkedSpan, trigger) -> bool:
        token = root(item)
        if token.dep_ in allowed_object_deps and token.head == trigger:
            return True
        if token.dep_ in {"pobj", "obj"} and token.head.lower_ in preps:
            return token.head.head == trigger or token.head.head.head == trigger
        if (
            trigger.lemma_.casefold() == "sign"
            and token.dep_ in {"dobj", "obj"}
            and token.head == trigger
            and any(child.lower_ == "for" for child in trigger.children)
        ):
            return True
        return False

    for trigger in triggers:
        if any(ancestor.lemma_.casefold() in {"reject", "decline", "refuse"}
               for ancestor in trigger.ancestors):
            continue
        sources = [item for item in before_people if subject_of(item, trigger)]
        targets = [item for item in after_clubs if target_of(item, trigger)]
        targets = [
            item for item in targets
            if not (
                root(item).ent_type_ == "GPE"
                and any(
                    other.entity_id != item.entity_id
                    and other.start > item.end
                    and any(
                        token.lemma_.casefold() in {"sign", "join", "transfer"}
                        for token in doc[item.end:other.start]
                    )
                    for other in after_clubs
                )
            )
        ]
        if sources and targets:
            return Arguments(sources[-1], targets[0])
    return None
