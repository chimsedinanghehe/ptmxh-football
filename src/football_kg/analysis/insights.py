"""Player-career insights computed from structured career edges.

Only infobox and club-page edges count. Free-text matches mislink generic club
names (every "United" resolved to United SC), which turns into fake club pairs.
A club page lists its current squad without years or loan status, so when the
player's infobox already records stints at that club, the infobox wins.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from itertools import combinations
from statistics import median, quantiles

from football_kg.models.entity import Entity
from football_kg.models.relation import Relation


STRUCTURED_METHODS = frozenset({"infobox", "club_page"})
MIN_AGE = 15
MAX_AGE = 40


@dataclass(frozen=True)
class Stint:
    edge_id: str
    player_id: str
    club_id: str
    relation_type: str
    start_year: int | None
    end_year: int | None
    source_url: str | None


@dataclass(frozen=True)
class ClubPair:
    club_a: str
    club_b: str
    club_a_players: int
    club_b_players: int
    shared: dict[str, tuple[list[Stint], list[Stint]]]

    @property
    def shared_count(self) -> int:
        return len(self.shared)

    @property
    def jaccard(self) -> float:
        return self.shared_count / (self.club_a_players + self.club_b_players - self.shared_count)


@dataclass(frozen=True)
class Signing:
    stint: Stint
    age: int


@dataclass(frozen=True)
class ClubAgeProfile:
    club_id: str
    signings: list[Signing]
    median_age: float
    q1_age: float
    q3_age: float


@dataclass(frozen=True)
class RecruitmentAges:
    clubs: list[ClubAgeProfile]
    overall_median_age: float | None
    signings_used: int


def career_stints(
    entities: Mapping[str, Entity],
    relations: Iterable[Relation],
    *,
    include_loans: bool,
) -> list[Stint]:
    career = [
        edge
        for edge in relations
        if str(edge.relation_type) in {"PLAYED_FOR", "LOANED_TO"}
        and edge.method in STRUCTURED_METHODS
        and entities[edge.source_id].entity_type == "Person"
        and entities[edge.target_id].entity_type == "Club"
    ]
    in_infobox = {(edge.source_id, edge.target_id) for edge in career if edge.method == "infobox"}
    relation_types = {"PLAYED_FOR", "LOANED_TO"} if include_loans else {"PLAYED_FOR"}
    return [
        Stint(
            edge_id=str(edge.edge_id),
            player_id=edge.source_id,
            club_id=edge.target_id,
            relation_type=str(edge.relation_type),
            start_year=edge.start_year,
            end_year=edge.end_year,
            source_url=_stint_source(edge, entities[edge.source_id]),
        )
        for edge in career
        if str(edge.relation_type) in relation_types
        and not (edge.method == "club_page" and (edge.source_id, edge.target_id) in in_infobox)
    ]


def _stint_source(edge: Relation, player: Entity) -> str | None:
    """An infobox stint is stated on the player's own page, even when merged with a squad list."""
    if edge.method == "infobox" and player.wikipedia_url in edge.source_urls:
        return player.wikipedia_url
    return edge.source_urls[0] if edge.source_urls else None


def shared_player_pairs(
    stints: Iterable[Stint],
    *,
    club_id: str | None,
    min_shared: int,
    limit: int,
) -> list[ClubPair]:
    """Club pairs ranked by how many players appeared for both."""
    by_player: dict[str, dict[str, list[Stint]]] = defaultdict(lambda: defaultdict(list))
    for stint in stints:
        by_player[stint.player_id][stint.club_id].append(stint)
    club_players: Counter[str] = Counter()
    pair_counts: Counter[tuple[str, str]] = Counter()
    for clubs in by_player.values():
        club_players.update(clubs.keys())
        pair_counts.update(combinations(sorted(clubs), 2))

    ranked = sorted(
        (
            (pair, count)
            for pair, count in pair_counts.items()
            if count >= min_shared and (club_id is None or club_id in pair)
        ),
        key=lambda item: (
            -item[1],
            -item[1] / (club_players[item[0][0]] + club_players[item[0][1]] - item[1]),
            item[0],
        ),
    )[:limit]
    return [
        ClubPair(
            club_a=club_a,
            club_b=club_b,
            club_a_players=club_players[club_a],
            club_b_players=club_players[club_b],
            shared={
                player_id: (clubs[club_a], clubs[club_b])
                for player_id, clubs in sorted(by_player.items())
                if club_a in clubs and club_b in clubs
            },
        )
        for (club_a, club_b), _ in ranked
    ]


def _birth_year(entity: Entity) -> int | None:
    return int(entity.birth_date[:4]) if entity.birth_date else None


def recruitment_ages(
    entities: Mapping[str, Entity],
    stints: Iterable[Stint],
    *,
    from_year: int,
    to_year: int,
    min_signings: int,
) -> RecruitmentAges:
    """Age of players when a structured PLAYED_FOR stint starts, grouped by club.

    A player listed twice for the same club and start year counts once.
    """
    seen: set[tuple[str, str, int]] = set()
    by_club: dict[str, list[Signing]] = defaultdict(list)
    for stint in stints:
        if stint.relation_type != "PLAYED_FOR" or stint.start_year is None:
            continue
        if not from_year <= stint.start_year <= to_year:
            continue
        birth_year = _birth_year(entities[stint.player_id])
        if birth_year is None:
            continue
        age = stint.start_year - birth_year
        key = (stint.player_id, stint.club_id, stint.start_year)
        if not MIN_AGE <= age <= MAX_AGE or key in seen:
            continue
        seen.add(key)
        by_club[stint.club_id].append(Signing(stint=stint, age=age))

    all_ages = [signing.age for signings in by_club.values() for signing in signings]
    clubs = []
    for club_id, signings in by_club.items():
        if len(signings) < min_signings:
            continue
        ages = [signing.age for signing in signings]
        q1, _, q3 = quantiles(ages, n=4)
        clubs.append(
            ClubAgeProfile(
                club_id=club_id,
                signings=sorted(signings, key=lambda item: (item.age, item.stint.player_id)),
                median_age=float(median(ages)),
                q1_age=q1,
                q3_age=q3,
            )
        )
    clubs.sort(key=lambda item: (item.median_age, -len(item.signings), item.club_id))
    return RecruitmentAges(
        clubs=clubs,
        overall_median_age=float(median(all_ages)) if all_ages else None,
        signings_used=len(all_ages),
    )
