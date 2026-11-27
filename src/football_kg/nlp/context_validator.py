import re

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
        if not any(
            cue in lowered
            for cue in (
                "tactic",
                "style",
                "principle",
                "philosophy",
                "coaching",
                "idea of football",
                "manager",
                "playing under",
                "inspiration",
                "mentor",
                "training method",
                "influence",
            )
        ):
            return "insufficient_context"
        if match.rule_id == "page_source_targets_after_list_v1" and not any(
            cue in lowered for cue in ("influence", "inspiration", "inspired", "philosophy")
        ):
            return "insufficient_context"
        if match.rule_id == "sources_before_page_target_v1" and not any(
            cue in lowered for cue in ("as an inspiration", "tactical inspiration")
        ):
            return "insufficient_context"
    elif match.relation == "REPRESENTED_BY":
        if not source_roles.intersection({"player", "coach"}) or "agent" not in target_roles:
            return "entity_type_mismatch"
        if not any(cue in lowered for cue in ("agent", "represent", "representation", "client")):
            return "insufficient_context"
    elif match.relation == "BROKERED_TRANSFER":
        if (
            "agent" not in source_roles
            or "player" not in target_roles
            or not arguments.context_club
        ):
            return "entity_type_mismatch"
    elif match.relation == "CONFLICTED_WITH":
        if not source_roles.intersection({"player", "coach"}) or not target_roles.intersection(
            {"player", "coach"}
        ):
            return "entity_type_mismatch"
        if match.rule_id == "public_dispute_v2" and "fell out with or " in lowered:
            return "ambiguous_conflict_target"
        if match.rule_id == "coordinated_fell_out_v2" and any(
            cue in lowered
            for cue in (
                "fell out of favour",
                "fell out of favor",
                "fell out of contention",
            )
        ):
            return "non_interpersonal_fall"
        if match.rule_id == "page_subject_self_between_v1" and "altercation" not in lowered:
            return "insufficient_context"
        if match.rule_id == "page_subject_physical_assault_v1" and not any(
            cue in lowered for cue in ("by the throat", "around the throat", "altercation")
        ):
            return "insufficient_context"
        if match.rule_id == "eye_poking_v1" and not (
            "eye" in lowered and any(cue in lowered for cue in ("brawl", "incident", "match"))
        ):
            return "insufficient_context"
        if match.rule_id == "personal_rivalry_v1":
            return None
        if not any(
            cue in lowered
            for cue in (
                "football",
                "club",
                "team",
                "coach",
                "manager",
                "player",
                "teammate",
                "midfielder",
                "defender",
                "goalkeeper",
                "referee",
                "match",
                "training",
                "international",
                "tournament",
                "touchline",
            )
        ):
            return "insufficient_context"
    elif match.relation == "LEFT_CLUB_DUE_TO_CONFLICT":
        if (
            not source_roles.intersection({"player", "coach"})
            or arguments.target.entity_type != "Club"
            or arguments.context_person is None
        ):
            return "entity_type_mismatch"
        departure = ("left", "leave", "depart", "resign", "sold", "transfer")
        conflict = ("falling out", "fell out", "dispute", "conflict", "clashed")
        if not any(cue in lowered for cue in departure) or not any(
            cue in lowered for cue in conflict
        ):
            return "missing_causal_departure_cue"
    if match.relation == "LOANED_TO" and "loan" not in lowered:
        return "missing_loan_cue"
    if match.relation == "TRANSFERRED_TO":
        if any(
            cue in lowered
            for cue in ("academy", "youth", "under-18", "under-21", "reserve team")
        ) or re.search(r"\bat the age of\b", lowered):
            return "non_transfer_context"
        if re.search(
            r"\b(?:due|set|expected|poised|scheduled|agreed)\s+to\s+"
            r"(?:sign|join|move|transfer)\b",
            lowered,
        ):
            return "transfer_not_completed"
        if any(
            cue in lowered
            for cue in (
                "deal fell through",
                "move fell through",
                "transfer fell through",
                "opted not to sign",
                "opted not to join",
                "turned down the move",
                "turned down an offer",
                "failed to sign",
                "failed to join",
                "failed to complete",
            )
        ):
            return "transfer_not_completed"
    if match.relation == "TRANSFERRED_TO" and match.rule_id.startswith("joined_club_"):
        if not any(cue in lowered for cue in ("fee", "contract", "deal", "transfer", "permanent")):
            return "missing_transfer_cue"
    if match.relation == "TRANSFERRED_TO" and "loan" in lowered:
        return "wrong_relation_type"
    return None
