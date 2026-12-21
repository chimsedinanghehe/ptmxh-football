from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from urllib.parse import unquote

from football_kg.api.schemas import ChatCitation, EntitySummary, ReasoningEdge
from football_kg.chat.entity_resolution import is_season_title, normalize
from football_kg.chat.neo4j_repository import EvidenceBackedEdge, Neo4jChatRepository, cite_edge
from football_kg.chat.relation_scope import supports_country


@dataclass
class ClubAnswer:
    answer: str
    facts: list[str] = field(default_factory=list)
    citations: list[ChatCitation] = field(default_factory=list)
    partial: bool = False
    edges: list[ReasoningEdge] = field(default_factory=list)


class Citations:
    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.indexes: dict[str, int] = {}
        self.items: list[ChatCitation] = []
        self.cited_edges: dict[str, ReasoningEdge] = {}

    @property
    def edges(self) -> list[ReasoningEdge]:
        return list(self.cited_edges.values())

    def add(self, row: EvidenceBackedEdge) -> int | None:
        for item in row.evidence:
            if item.evidence_id in self.indexes:
                cite_edge(self.cited_edges, row, self.indexes[item.evidence_id])
                return self.indexes[item.evidence_id]
        if not row.evidence or len(self.items) >= self.limit:
            return None
        item = row.evidence[0]
        number = len(self.items) + 1
        self.indexes[item.evidence_id] = number
        self.items.append(
            ChatCitation(
                index=number,
                title=item.section or row.source.name,
                url=item.source_url,
                sentence=item.sentence,
            )
        )
        cite_edge(self.cited_edges, row, number)
        return number


def _season_keys(text: str) -> set[str]:
    seasons = set()
    for start, stop in re.findall(r"\b((?:19|20)\d{2})\s*[-/–—]\s*(\d{4}|\d{2})\b", text):
        next_year = int(start) + 1
        short = f"{next_year % 100:02}"
        if stop in {str(next_year), short}:
            seasons.add(f"{start}/{short}")
    return seasons


def _season_labels(seasons: set[str]) -> tuple[str, ...]:
    return tuple(
        sorted(
            f"{season[:4]}{separator}{end}"
            for season in seasons
            for separator in ("/", "-", "–", "—")
            for end in (season[-2:], str(int(season[:4]) + 1))
        )
    )


def _dated_records(rows: list[EvidenceBackedEdge]) -> list[EvidenceBackedEdge]:
    dated = []
    for row in rows:
        start, end = row.edge.start_year, row.edge.end_year
        if start is None or end is None:
            continue
        sources = [
            item
            for item in row.evidence
            if item.sentence.casefold().startswith("career table for ")
            or {str(start), str(end)} <= set(re.findall(r"\b(?:19|20)\d{2}\b", item.sentence))
        ]
        if sources:
            dated.append(replace(row, evidence=sources))
    return dated


def _overlapping_memberships(
    rows: list[EvidenceBackedEdge],
    player_id: str,
) -> dict[str, tuple[int, int, EvidenceBackedEdge, EvidenceBackedEdge]]:
    rows = _dated_records(rows)
    own_spells = [row for row in rows if row.source.entity_id == player_id]
    overlaps: dict[str, tuple[int, int, EvidenceBackedEdge, EvidenceBackedEdge]] = {}
    for row in rows:
        identifier = row.source.entity_id
        if identifier == player_id:
            continue
        for own in own_spells:
            own_start, own_end = own.edge.start_year, own.edge.end_year
            peer_start, peer_end = row.edge.start_year, row.edge.end_year
            start, end = max(own_start, peer_start), min(own_end, peer_end)
            previous = overlaps.get(identifier)
            # A shared boundary year alone cannot establish an overlap.
            if start < end and (previous is None or end - start > previous[1] - previous[0]):
                overlaps[identifier] = (start, end, own, row)
    return overlaps


def answer_club_teammates(
    repo: Neo4jChatRepository,
    question: str,
    player: EntitySummary,
    club: EntitySummary,
    *,
    other: EntitySummary | None = None,
    max_citations: int,
    requested_seasons: tuple[str, ...] | None = None,
) -> ClubAnswer:
    if requested_seasons is None:
        seasons = _season_keys(question)
    else:
        seasons = set().union(*map(_season_keys, requested_seasons))
    if requested_seasons is None and not seasons and re.search(
        r"\b(?:mua(?: giai)?|nam) (?:19|20)\d{2}\b", normalize(question),
    ):
        return ClubAnswer("Bạn muốn kiểm tra mùa giải nào, chẳng hạn 2022/23?")
    other_id = other.entity_id if other else None
    rows = repo.club_teammates(
        player.entity_id,
        club.entity_id,
        other_id=other_id,
        seasons=_season_labels(seasons),
    )
    citations = Citations(max_citations)
    listed: dict[str, tuple[str, set[str], set[int]]] = {}
    facts: list[str] = []
    for row in rows:
        peer = row.target if row.source.entity_id == player.entity_id else row.source
        recorded = set().union(*map(_season_keys, row.edge.seasons))
        verified: set[str] = set()
        markers: set[int] = set()
        for season in sorted(recorded & seasons if seasons else recorded):
            season_sources = [
                item
                for item in row.evidence
                if season
                in _season_keys(f"{item.sentence} {item.section or ''} {unquote(item.source_url)}")
            ]
            if (
                season_sources
                and (marker := citations.add(replace(row, evidence=season_sources))) is not None
            ):
                verified.add(season)
                markers.add(marker)
        if not markers and not seasons and (marker := citations.add(row)) is not None:
            markers.add(marker)
        if not markers:
            continue
        _, known_seasons, sources = listed.setdefault(peer.entity_id, (peer.name, set(), set()))
        known_seasons.update(verified)
        sources.update(markers)
        refs = " ".join(f"[{number}]" for number in sorted(markers))
        facts.append(f"- {row.source.name} --TEAMMATE_OF--> {row.target.name} ({club.name}) {refs}")
    if listed:
        names = []
        for name, known_seasons, sources in listed.values():
            date = f" ({', '.join(sorted(known_seasons))})" if known_seasons else ""
            refs = ", ".join(str(number) for number in sorted(sources))
            names.append(f"{name}{date} [{refs}]")
        header = f"Đồng đội có dẫn chứng của {player.name} tại {club.name}"
        return ClubAnswer(
            "\n".join([header, *(f"- {name}" for name in names)]), facts, citations.items, edges=citations.edges
        )

    subject = f"{player.name} và {other.name}" if other else player.name
    missing = (
        f"Snapshot chưa có quan hệ đồng đội đã kiểm chứng cho {subject} tại {club.name.rstrip('.')}"
    )
    if seasons:
        return ClubAnswer(f"{missing} trong mùa giải được hỏi.")
    return answer_dated_teammates(
        repo, player, club=club, other=other, max_citations=max_citations,
    )


def answer_dated_teammates(
    repo: Neo4jChatRepository,
    player: EntitySummary,
    *,
    club: EntitySummary | None = None,
    other: EntitySummary | None = None,
    max_citations: int,
    result_limit: int | None = None,
    excluded_ids: set[str] | None = None,
) -> ClubAnswer:
    memberships = repo.dated_club_memberships(
        player.entity_id, club.entity_id if club else None,
        other_id=other.entity_id if other else None,
    )
    by_club: dict[str, list[EvidenceBackedEdge]] = {}
    for row in memberships:
        if not is_season_title(row.target.name):
            by_club.setdefault(row.target.entity_id, []).append(row)
    overlaps = [
        overlap for rows in by_club.values()
        for overlap in _overlapping_memberships(rows, player.entity_id).values()
    ]
    if club is None:
        overlaps.sort(key=lambda overlap: (
            -(overlap[1] - overlap[0]), -overlap[1], overlap[3].source.name.casefold(),
            overlap[3].source.entity_id, overlap[3].target.entity_id,
        ))

    subject = f"{player.name} và {other.name}" if other else player.name
    location = f" tại {club.name.rstrip('.')}" if club else ""
    missing = f"Snapshot chưa có quan hệ đồng đội đã kiểm chứng cho {subject}{location}."
    citations = Citations(max_citations)
    listings = []
    facts = []
    listed_ids: set[str] = set()
    for start, end, own, peer in overlaps:
        identifier = peer.source.entity_id
        if identifier in listed_ids or identifier in (excluded_ids or ()):
            continue
        if result_limit is not None and len(listings) >= result_limit:
            break
        evidence_slots = {
            row.evidence[0].evidence_id for row in (own, peer)
            if not any(item.evidence_id in citations.indexes for item in row.evidence)
        }
        if len(citations.items) + len(evidence_slots) > max_citations:
            continue
        left, right = citations.add(own), citations.add(peer)
        if left is None or right is None:
            continue
        listed_ids.add(identifier)
        refs = ", ".join(str(number) for number in sorted({left, right}))
        overlap_club = f" tại {peer.target.name.rstrip('.')}" if club is None else ""
        listings.append(
            f"- {peer.source.name}: {start}–{end}{overlap_club} [{refs}]"
        )
        for row, number in ((own, left), (peer, right)):
            fact = f"- {row.source.name} --PLAYED_FOR--> {row.target.name} [{number}]"
            if fact not in facts:
                facts.append(fact)
    if not listings:
        return ClubAnswer(missing)
    # Không có cạnh đồng đội nhưng cùng thi đấu cho một CLB hơn một năm: là đồng đội trong giai đoạn đó.
    header = (
        f"{subject} là đồng đội{location} trong giai đoạn cùng thi đấu (suy ra từ thời gian ở CLB):"
        if other else f"Đồng đội của {player.name}{location}, suy ra từ thời gian cùng thi đấu ở CLB:"
    )
    answer = "\n".join([header, *listings])
    return ClubAnswer(answer, facts, citations.items, edges=citations.edges, partial=True)


def asks_for_shared_club(question: str) -> bool:
    text = normalize(question)
    return (
        bool(re.search(r"\b(?:clb|cau lac bo|doi(?: bong)?) nao\b", text))
        and bool(
            re.search(
                r"\b(?:cung (?:tung )?(?:thi dau|choi|da|khoac ao)|(?:thi dau|choi|da) cung"
                r"|dong doi|(?:chung|cung) (?:clb|cau lac bo|doi(?: bong)?) nao)\b",
                text,
            )
        )
        and not re.search(r"\b(?:19|20)\d{2}\b", text)
    )


def answer_shared_club(
    repo: Neo4jChatRepository,
    left: EntitySummary,
    right: EntitySummary,
    *,
    max_citations: int,
    country: tuple[str, ...] = (),
) -> ClubAnswer:
    player_ids = [left.entity_id, right.entity_id]
    citations = Citations(max_citations)
    confirmed: dict[str, str] = {}
    facts: list[str] = []
    playing_rows = repo.club_edges(player_ids) if country else None

    def locate(club: EntitySummary, rows: list[EvidenceBackedEdge]) -> tuple[bool, int | None]:
        names = [club.name, *club.aliases]
        if not country or supports_country(club.country, names, [], country):
            return True, None
        for row in rows:
            matches = [
                item
                for item in row.evidence
                if supports_country(None, names, [item.sentence], country)
            ]
            if matches and (marker := citations.add(replace(row, evidence=matches))) is not None:
                return True, marker
        return False, None

    def refs(*markers: int | None) -> str:
        return "[" + ", ".join(str(n) for n in dict.fromkeys(markers) if n is not None) + "]"

    for row in repo.context_edges(
        player_ids,
        [],
        limit=100,
        require_evidence=True,
        relation_types={"TEAMMATE_OF"},
        include_neighbors=False,
    ):
        if not row.context_club_id:
            continue
        club = repo.entity_name_index.by_id.get(row.context_club_id)
        if not club or club.summary.entity_type != "Club" or is_season_title(club.summary.name):
            continue
        in_scope, location_ref = locate(
            club.summary,
            [
                row,
                *(
                    item
                    for item in playing_rows or []
                    if item.target.entity_id == row.context_club_id
                ),
            ],
        )
        if not in_scope:
            continue
        marker = citations.add(row)
        if marker is not None:
            confirmed.setdefault(
                row.context_club_id, f"- {club.summary.name} {refs(marker, location_ref)}"
            )
            facts.append(
                f"- {left.name} --TEAMMATE_OF--> {right.name} ({club.summary.name}) [{marker}]"
            )
    if confirmed:
        return ClubAnswer(
            "\n".join(
                [
                    f"Snapshot ghi nhận {left.name} và {right.name} là đồng đội tại:",
                    *confirmed.values(),
                ]
            ),
            facts,
            citations.items, edges=citations.edges,
        )

    clubs_by_player: dict[str, dict[str, list[EvidenceBackedEdge]]] = {
        identifier: {} for identifier in player_ids
    }
    for row in playing_rows if playing_rows is not None else repo.club_edges(player_ids):
        if not is_season_title(row.target.name):
            clubs_by_player[row.source.entity_id].setdefault(row.target.entity_id, []).append(row)
    left_clubs, right_clubs = (clubs_by_player[identifier] for identifier in player_ids)
    if not left_clubs or not right_clubs:
        return ClubAnswer(
            f"Snapshot chưa có đủ hồ sơ CLB của {left.name} và {right.name} để đối chiếu."
        )

    def cite(row: EvidenceBackedEdge) -> int | None:
        marker = citations.add(row)
        if marker is not None:
            fact = f"- {row.source.name} --{row.edge.relation_type}--> {row.target.name} [{marker}]"
            if fact not in facts:
                facts.append(fact)
        return marker

    overlapping: list[str] = []
    other_shared: list[str] = []
    for identifier in sorted(left_clubs.keys() & right_clubs.keys()):
        left_rows, right_rows = left_clubs[identifier], right_clubs[identifier]
        combined = [*left_rows, *right_rows]
        in_scope, location_ref = locate(left_rows[0].target, combined)
        if not in_scope:
            continue
        overlap = _overlapping_memberships(combined, left.entity_id).get(right.entity_id)
        name = left_rows[0].target.name
        if overlap:
            start, end, own, peer = overlap
            if (left_ref := cite(own)) and (right_ref := cite(peer)):
                overlapping.append(
                    f"- {name}: mốc năm trong hai hồ sơ giao nhau từ {start} đến {end} {refs(left_ref, right_ref, location_ref)}."
                )
        else:
            dated = _dated_records(combined)
            left_dated = [row for row in dated if row.source.entity_id == left.entity_id]
            right_dated = [row for row in dated if row.source.entity_id == right.entity_id]
            left_row = left_dated[0] if left_dated else left_rows[0]
            right_row = right_dated[0] if right_dated else right_rows[0]
            if (left_ref := cite(left_row)) and (right_ref := cite(right_row)):
                separated = len(dated) == len(combined) and all(
                    a.edge.end_year < b.edge.start_year or b.edge.end_year < a.edge.start_year
                    for a in left_dated
                    for b in right_dated
                )
                note = (
                    "các giai đoạn ghi nhận không trùng nhau"
                    if separated
                    else "chưa đủ mốc để xác nhận thời gian trùng nhau"
                )
                other_shared.append(f"- {name}: {note} {refs(left_ref, right_ref, location_ref)}.")
    if overlapping or other_shared:
        return ClubAnswer(
            "\n".join(
                [
                    f"Đối chiếu hồ sơ CLB của {left.name} và {right.name}.",
                    *overlapping,
                    *other_shared,
                    "Các hồ sơ này chưa xác nhận họ từng cùng ra sân.",
                ]
            ),
            facts,
            citations.items, edges=citations.edges,
            partial=True,
        )

    if country:
        return ClubAnswer("Snapshot chưa có đủ dẫn chứng về CLB chung tại quốc gia bạn hỏi.")

    if not (left_clubs.keys() & right_clubs.keys()):

        def career_row(clubs: dict[str, list[EvidenceBackedEdge]]) -> EvidenceBackedEdge:
            rows = [row for group in clubs.values() for row in group]
            return next(iter(_dated_records(rows)), rows[0])

        if (left_ref := cite(career_row(left_clubs))) and (
            right_ref := cite(career_row(right_clubs))
        ):
            return ClubAnswer(
                f"Trong dữ liệu hiện có, chưa ghi nhận CLB chung giữa {left.name} và {right.name}. "
                f"Kết quả dựa trên hồ sơ CLB đã lưu của hai người [{left_ref}, {right_ref}].",
                facts,
                citations.items, edges=citations.edges,
                partial=True,
            )
    return ClubAnswer(
        f"Snapshot chưa có đủ nguồn để đối chiếu các CLB của {left.name} và {right.name}."
    )
