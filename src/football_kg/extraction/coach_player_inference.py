from datetime import date

from football_kg.models.membership import ManagerSpell, RosterMembership
from football_kg.models.relation import Relation
from football_kg.preprocessing.time_normalizer import intervals_overlap, season_bounds


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _overlaps(spell: ManagerSpell, membership: RosterMembership) -> bool:
    if membership.season_id in spell.seasons:
        return True
    if spell.start_date and spell.end_date:
        roster_start, roster_end = season_bounds(membership.season_id)
        return intervals_overlap(_date(spell.start_date), _date(spell.end_date), roster_start, roster_end)
    return False


def infer_coached_players(
    spells: list[ManagerSpell], memberships: list[RosterMembership]
) -> list[Relation]:
    result: list[Relation] = []
    for spell in spells:
        if spell.role not in {"head_coach", "manager", "interim_manager"}:
            continue
        for membership in memberships:
            if (
                membership.player_id == spell.coach_id
                or membership.club_id != spell.club_id
                or membership.squad_level != "senior"
                or membership.roster_status != "confirmed"
                or not _overlaps(spell, membership)
            ):
                continue
            result.append(
                Relation(
                    source_id=spell.coach_id,
                    target_id=membership.player_id,
                    relation_type="COACHED_PLAYER",
                    context_club_id=spell.club_id,
                    start_date=spell.start_date,
                    end_date=spell.end_date,
                    seasons=[membership.season_id],
                    temporal_granularity=spell.temporal_granularity,
                    method="temporal_inference",
                    rule_ids=["manager_roster_overlap_v1"],
                    confidence_tier="structured_high",
                    verification_status="accepted",
                    evidence_refs=sorted(set(spell.evidence_refs + membership.evidence_refs)),
                    source_urls=sorted({spell.source_url, membership.source_url}),
                    derived_from=[spell.managerial_spell_id, membership.membership_id],
                    event_key=spell.managerial_spell_id,
                )
            )
    return result
