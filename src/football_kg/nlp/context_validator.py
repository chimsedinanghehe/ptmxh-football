from football_kg.nlp.argument_extractor import Arguments
from football_kg.nlp.matcher_rules import RuleMatch


def validate_context(match: RuleMatch, arguments: Arguments, sentence: str) -> str | None:
    lowered = sentence.lower()
    source_roles = set(arguments.source.roles)
    target_roles = set(arguments.target.roles)
    if match.relation in {"PLAYED_FOR", "LOANED_TO", "TRANSFERRED_TO"}:
        if "player" not in source_roles or arguments.target.entity_type != "Club":
            return "entity_type_mismatch"
    elif match.relation == "MANAGED_CLUB":
        if "coach" not in source_roles or arguments.target.entity_type != "Club":
            return "entity_type_mismatch"
        if not any(cue in lowered for cue in ("manager", "head coach", "managed")):
            return "missing_role_cue"
    elif match.relation == "ASSISTANT_TO":
        if "coach" not in source_roles or "coach" not in target_roles:
            return "entity_type_mismatch"
        if not any(cue in lowered for cue in ("assistant", "assisted")):
            return "missing_role_cue"
    elif match.relation == "TACTICALLY_INFLUENCED_BY":
        if "coach" not in source_roles or "coach" not in target_roles:
            return "entity_type_mismatch"
        if not any(cue in lowered for cue in ("tactic", "style", "principle")):
            return "insufficient_context"
    elif match.relation == "BROKERED_TRANSFER":
        if "agent" not in source_roles or "player" not in target_roles or not arguments.context_club:
            return "entity_type_mismatch"
    elif match.relation == "CONFLICTED_WITH":
        if not source_roles.intersection({"player", "coach"}) or not target_roles.intersection(
            {"player", "coach"}
        ):
            return "entity_type_mismatch"
        if not any(cue in lowered for cue in ("football", "club", "team", "coach", "player")):
            return "insufficient_context"
    if match.relation == "LOANED_TO" and "loan" not in lowered:
        return "missing_loan_cue"
    if match.relation == "TRANSFERRED_TO" and "loan" in lowered:
        return "wrong_relation_type"
    return None

