from dataclasses import dataclass

from football_kg.nlp.entity_linker import LinkedSpan
from football_kg.nlp.matcher_rules import RuleMatch


@dataclass(frozen=True)
class Arguments:
    source: LinkedSpan
    target: LinkedSpan
    context_club: LinkedSpan | None = None


def extract_arguments(match: RuleMatch, entities: list[LinkedSpan]) -> Arguments | None:
    before = [entity for entity in entities if entity.end <= match.start]
    after = [entity for entity in entities if entity.start >= match.end]
    people_before = [entity for entity in before if entity.entity_type == "Person"]
    people_after = [entity for entity in after if entity.entity_type == "Person"]
    clubs_after = [entity for entity in after if entity.entity_type == "Club"]

    if match.relation in {"PLAYED_FOR", "MANAGED_CLUB", "LOANED_TO", "TRANSFERRED_TO"}:
        if people_before and clubs_after:
            return Arguments(people_before[-1], clubs_after[0])
    elif match.relation == "BROKERED_TRANSFER":
        agents = [entity for entity in people_before if "agent" in entity.roles]
        players = [entity for entity in people_after if "player" in entity.roles]
        if agents and players and clubs_after:
            return Arguments(agents[-1], players[0], clubs_after[-1])
    elif match.relation == "ASSISTANT_TO" and "passive" in match.rule_id:
        if people_before and people_after:
            return Arguments(people_after[0], people_before[-1])
    elif match.relation in {
        "ASSISTANT_TO",
        "TACTICALLY_INFLUENCED_BY",
        "CONFLICTED_WITH",
    }:
        if people_before and people_after:
            return Arguments(people_before[-1], people_after[0])
    return None

