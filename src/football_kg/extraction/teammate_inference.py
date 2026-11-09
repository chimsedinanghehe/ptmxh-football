from collections import defaultdict
from itertools import combinations

from football_kg.models.membership import RosterMembership
from football_kg.models.relation import Relation


def infer_teammates(memberships: list[RosterMembership]) -> list[Relation]:
    by_club_season: dict[tuple[str, str], list[RosterMembership]] = defaultdict(list)
    for membership in memberships:
        if membership.squad_level == "senior" and membership.roster_status == "confirmed":
            by_club_season[(membership.club_id, membership.season_id)].append(membership)

    aggregate: dict[tuple[str, str, str], dict[str, set[str]]] = {}
    for (club_id, season_id), rows in by_club_season.items():
        unique = {row.player_id: row for row in rows}
        for player_a, player_b in combinations(sorted(unique), 2):
            first, second = unique[player_a], unique[player_b]
            key = (player_a, player_b, club_id)
            bucket = aggregate.setdefault(
                key,
                {"seasons": set(), "evidence": set(), "sources": set(), "derived": set()},
            )
            bucket["seasons"].add(season_id)
            bucket["evidence"].update(first.evidence_refs + second.evidence_refs)
            bucket["sources"].update([first.source_url, second.source_url])
            bucket["derived"].update([first.membership_id, second.membership_id])

    result = []
    for (player_a, player_b, club_id), bucket in sorted(aggregate.items()):
        result.append(
            Relation(
                source_id=player_a,
                target_id=player_b,
                relation_type="TEAMMATE_OF",
                context_club_id=club_id,
                seasons=sorted(bucket["seasons"]),
                temporal_granularity="season",
                method="temporal_inference",
                rule_ids=["confirmed_senior_roster_overlap_v1"],
                confidence_tier="structured_high",
                verification_status="accepted",
                evidence_refs=sorted(bucket["evidence"]),
                source_urls=sorted(bucket["sources"]),
                derived_from=sorted(bucket["derived"]),
            )
        )
    return result

