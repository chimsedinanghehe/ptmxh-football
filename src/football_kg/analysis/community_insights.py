"""What a Leiden community is, and how players move between communities.

Built on the structured career stints of insights.py. A community is described by the
national teams of its players and the leagues of its clubs, both read from infoboxes;
moves are consecutive permanent stints of one player at two different clubs.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from statistics import median, quantiles

from football_kg.analysis.insights import MAX_AGE, MIN_AGE, Stint
from football_kg.models.entity import Entity

# A community is described by its leading national teams: the most common ones, in order, until
# they cover LEADING_COVER of the players whose infobox states one (at most LEADING_MAX).
# A league joins the description only when it alone covers DOMINANT_SHARE of the clubs stating one.
LEADING_COVER = 0.5
LEADING_MAX = 3
DOMINANT_SHARE = 0.4
MIN_KNOWN = 3
# A community is named by its NAME_CLUBS most central clubs.
NAME_CLUBS = 3
# Main communities hold at least MAIN_SHARE of all nodes. The rest are mostly single nodes with
# no edge at all, which Leiden can only leave on their own.
MAIN_SHARE = 0.01
# Club name affixes that only say "football club" in some language.
_CLUB_AFFIXES = {"FC", "AFC", "CF", "SC", "SL", "CP", "FK", "SK"}


@dataclass(frozen=True)
class Composition:
    """How often each value occurs among the members whose infobox states one."""

    counts: list[tuple[str, int]]
    known: int
    total: int

    def dominant(self) -> str | None:
        if self.known < MIN_KNOWN or not self.counts:
            return None
        value, count = self.counts[0]
        return value if count / self.known >= DOMINANT_SHARE else None

    def leading(self) -> list[str]:
        if self.known < MIN_KNOWN:
            return []
        values, covered = [], 0
        for value, count in self.counts[:LEADING_MAX]:
            values.append(value)
            covered += count
            if covered / self.known >= LEADING_COVER:
                break
        return values


@dataclass(frozen=True)
class CommunityProfile:
    community_id: str
    name: str
    description: str
    players: Composition
    clubs: Composition
    era: tuple[int, int, int] | None


@dataclass(frozen=True)
class Move:
    """A player leaving the club of stint `before` for the club of the next stint `after`."""

    player_id: str
    before: Stint
    after: Stint
    age: int | None

    @property
    def from_club(self) -> str:
        return self.before.club_id

    @property
    def to_club(self) -> str:
        return self.after.club_id

    @property
    def year(self) -> int:
        return self.after.start_year or 0


def _composition(values: list[str | None]) -> Composition:
    known = [value for value in values if value]
    return Composition(
        counts=sorted(Counter(known).items(), key=lambda item: (-item[1], item[0])),
        known=len(known),
        total=len(values),
    )


def _decade(year: int) -> str:
    return f"thập niên {year // 10 * 10}"


def _is_affix(word: str) -> bool:
    return word.replace(".", "").upper() in _CLUB_AFFIXES


def short_club_name(name: str) -> str:
    """'Chelsea F.C.' -> 'Chelsea', 'FC Bayern Munich' -> 'Bayern Munich'."""
    words = name.split()
    while len(words) > 1 and _is_affix(words[-1]):
        words.pop()
    while len(words) > 1 and _is_affix(words[0]):
        words.pop(0)
    return " ".join(words)


def main_communities(sizes: Mapping[str, int]) -> set[str]:
    total = sum(sizes.values())
    return {community_id for community_id, size in sizes.items() if size >= total * MAIN_SHARE}


def community_profile(
    community_id: str,
    ranked_members: list[str],
    entities: Mapping[str, Entity],
    stints: Iterable[Stint],
) -> CommunityProfile:
    """Name a community by its most central clubs and describe it by nationality, league and era.

    `ranked_members` lists the members most central first. A community without clubs is named by
    its most central members. The era is the quartiles of start years of stints at its clubs.
    """
    member_ids = set(ranked_members)
    people = [entities[item] for item in ranked_members if entities[item].entity_type == "Person"]
    clubs = [entities[item] for item in ranked_members if entities[item].entity_type == "Club"]
    players = _composition([person.nationality for person in people if "player" in person.roles])
    leagues = _composition([club.league for club in clubs])
    years = sorted(
        stint.start_year
        for stint in stints
        if stint.club_id in member_ids and stint.start_year is not None
    )
    era = None
    if len(years) >= 2:
        q1, mid, q3 = quantiles(years, n=4)
        era = (round(q1), round(mid), round(q3))
    elif years:
        era = (years[0], years[0], years[0])
    named = clubs or [entities[item] for item in ranked_members]
    name = " · ".join(short_club_name(item.name) for item in named[:NAME_CLUBS])
    parts = [", ".join(nations)] if (nations := players.leading()) else []
    if league := leagues.dominant():
        parts.append(league)
    if era:
        parts.append(_decade(era[1]))
    return CommunityProfile(
        community_id=community_id,
        name=name,
        description=" · ".join(parts),
        players=players,
        clubs=leagues,
        era=era,
    )


def career_moves(entities: Mapping[str, Entity], stints: Iterable[Stint]) -> list[Move]:
    """Each change of club between a player's consecutive dated permanent stints."""
    by_player: dict[str, list[Stint]] = defaultdict(list)
    for stint in stints:
        if stint.relation_type == "PLAYED_FOR" and stint.start_year is not None:
            by_player[stint.player_id].append(stint)
    moves = []
    for player_id, career in by_player.items():
        career.sort(key=lambda item: (item.start_year, item.end_year or item.start_year, item.edge_id))
        birth = entities[player_id].birth_date
        for before, after in zip(career, career[1:]):
            if before.club_id == after.club_id:
                continue
            age = after.start_year - int(birth[:4]) if birth else None
            moves.append(
                Move(
                    player_id=player_id,
                    before=before,
                    after=after,
                    age=age if age is not None and MIN_AGE <= age <= MAX_AGE else None,
                )
            )
    return moves


def flows_between(
    moves: Iterable[Move], community_of: Mapping[str, str]
) -> dict[tuple[str, str], list[Move]]:
    """Moves grouped by (from community, to community); a pair with equal ends stays inside."""
    flows: dict[tuple[str, str], list[Move]] = defaultdict(list)
    for move in moves:
        source, target = community_of.get(move.from_club), community_of.get(move.to_club)
        if source and target:
            flows[(source, target)].append(move)
    return dict(flows)


def median_age(moves: Iterable[Move]) -> float | None:
    ages = [move.age for move in moves if move.age is not None]
    return float(median(ages)) if ages else None


def bridge_players(
    stints: Iterable[Stint], community_of: Mapping[str, str], *, min_communities: int
) -> list[tuple[str, list[str]]]:
    """Players whose clubs span at least min_communities communities, widest first."""
    spans: dict[str, set[str]] = defaultdict(set)
    for stint in stints:
        if community := community_of.get(stint.club_id):
            spans[stint.player_id].add(community)
    return sorted(
        (
            (player_id, sorted(communities))
            for player_id, communities in spans.items()
            if len(communities) >= min_communities
        ),
        key=lambda item: (-len(item[1]), item[0]),
    )


def participation(
    neighbors: Mapping[str, Iterable[str]], community_of: Mapping[str, str]
) -> dict[str, tuple[float, Counter[str]]]:
    """Participation coefficient of each node and how its links spread over communities.

    P = 1 − Σ_c (k_c / k)², where k_c counts the node's distinct neighbours in community c
    (Guimerà & Amaral, 2005). P is 0 when every link stays in one community and grows as
    the links spread evenly over more communities.
    """
    result = {}
    for node, linked in neighbors.items():
        spread = Counter(community_of[item] for item in set(linked) if item in community_of)
        degree = sum(spread.values())
        if degree:
            result[node] = (1 - sum((count / degree) ** 2 for count in spread.values()), spread)
    return result

