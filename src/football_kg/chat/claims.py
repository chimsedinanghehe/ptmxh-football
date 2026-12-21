"""Kiểm chứng mệnh đề quan hệ (X, quan hệ, Y, năm) mà người dùng hỏi, khẳng định hay ngầm định.

"X có từng đá cho Y không?", "bạn quên Real Madrid rồi", "vì sao Messi rời Real năm 2010?" đều là
một mệnh đề. Code kết luận từ đồ thị; model không quyết định đúng sai (model 4B từng viết "Đúng,
... đến 2021" cho câu hỏi "đến 2015 đúng không?").

Mỗi quan hệ có một chiến lược trong ``STRATEGIES``:
- cạnh có dẫn chứng thì đúng;
- đồng đội và HLV của cầu thủ suy ra từ thời gian cùng ở một CLB (bảng sự nghiệp infobox);
- "sai" chỉ khi bảng sự nghiệp của X cho quan hệ đó có trong đồ thị mà Y không nằm trong.
  Cạnh rút từ câu văn không bao giờ đủ để nói "không": thiếu bảng sự nghiệp là chưa đủ dữ liệu.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Literal

from football_kg.api.schemas import ChatCitation, EntitySummary, ReasoningEdge
from football_kg.chat.club_teammates import Citations
from football_kg.chat.entity_resolution import is_season_title, normalize
from football_kg.chat.neo4j_repository import EvidenceBackedEdge, Neo4jChatRepository


YearRole = Literal["start", "end", "during", "season", "before", "after"]
Status = Literal["fully_grounded", "partially_grounded", "insufficient_evidence"]
PLAYING = ("PLAYED_FOR", "LOANED_TO")
MANAGING = ("MANAGED_CLUB",)
CAREER_TABLE = "career table for "


@dataclass(frozen=True)
class Claim:
    subject: EntitySummary
    relation: str
    object: EntitySummary
    club: EntitySummary | None = None  # phạm vi CLB của đồng đội / HLV ("đồng đội ở Arsenal")
    years: tuple[tuple[YearRole, int], ...] = ()
    negated: bool = False
    asks_why: bool = False
    # Câu hỏi khác ("năm nào", "đồng đội ở Y là ai") coi quan hệ là đúng: chỉ lên tiếng khi nó sai.
    presupposed: bool = False


@dataclass(frozen=True)
class Period:
    start: int
    end: int | None  # None: còn tiếp diễn

    def covers(self, role: YearRole, year: int, now: int) -> bool:
        end = now if self.end is None else self.end
        return {
            "start": self.start == year,
            "end": self.end == year,
            "during": self.start <= year <= end,
            # Mùa "2009/10" bắt đầu năm 2009: giai đoạn 2004–2009 đã kết thúc trước mùa đó.
            "season": self.start <= year < max(end if self.end is not None else end + 1, self.start + 1),
            "before": self.start < year,
            "after": end > year,
        }[role]

    def label(self) -> str:
        if self.end is None:
            return f"{self.start}–nay"
        return str(self.start) if self.end == self.start else f"{self.start}–{self.end}"


@dataclass(frozen=True)
class Link:
    """Một dẫn chứng của quan hệ: cạnh nguồn, CLB và giai đoạn (None khi đồ thị không ghi năm)."""

    rows: tuple[EvidenceBackedEdge, ...]
    period: Period | None
    club: EntitySummary | None = None


@dataclass(frozen=True)
class Confirmed:
    links: tuple[Link, ...]
    derived: bool = False
    years_unchecked: bool = False


@dataclass(frozen=True)
class Possible:
    links: tuple[Link, ...]


@dataclass(frozen=True)
class WrongTime:
    links: tuple[Link, ...]


@dataclass(frozen=True)
class Contradicted:
    known: tuple[EvidenceBackedEdge, ...] = ()  # bảng sự nghiệp của X: các CLB đã đá / dẫn dắt


@dataclass(frozen=True)
class Unknown:
    known: tuple[EvidenceBackedEdge, ...] = ()


Verdict = Confirmed | Possible | WrongTime | Contradicted | Unknown


@dataclass(frozen=True)
class Facts:
    """Cạnh của các đầu mệnh đề, nạp một lần cho mọi chiến lược."""

    clubs: tuple[EvidenceBackedEdge, ...]    # người → CLB: đá cho, cho mượn, dẫn dắt
    between: tuple[EvidenceBackedEdge, ...]  # cạnh trực tiếp giữa hai đầu, mọi loại
    now: int                                 # năm của snapshot: giới hạn giai đoạn còn tiếp diễn

    def spells(self, person_id: str, types: tuple[str, ...]) -> list[EvidenceBackedEdge]:
        return [
            row for row in self.clubs
            if row.source.entity_id == person_id and row.edge.relation_type in types
        ]

    def complete(self, person_id: str, types: tuple[str, ...]) -> bool:
        """Danh sách CLB đã biết là đầy đủ: có bảng sự nghiệp infobox, và với sự nghiệp thi đấu thì
        không có khoảng trống hơn một năm (bảng bị thiếu dòng khi nhập, vd. Čech thiếu Rennes)."""
        table = [
            row for row in self.spells(person_id, types)
            if any(item.sentence.casefold().startswith(CAREER_TABLE) for item in row.evidence)
        ]
        if not table:
            return False
        if types != PLAYING:
            return True  # HLV thất nghiệp giữa hai công việc là bình thường
        reached = None
        for period in sorted(filter(None, map(_period, table)), key=lambda period: period.start):
            if reached is not None and period.start > reached + 1:
                return False
            reached = max(reached or 0, self.now if period.end is None else period.end)
        return True

    def presence(self, row: EvidenceBackedEdge) -> list[Period]:
        """Những giai đoạn người đó thật sự ở CLB: trừ các mùa đi cho mượn ở CLB khác."""
        period = _period(row)
        if period is None:
            return []
        if row.edge.relation_type != "PLAYED_FOR":
            return [period]
        segments = [(period.start, self.now if period.end is None else period.end, period.end is None)]
        for loan in self.spells(row.source.entity_id, ("LOANED_TO",)):
            away = _period(loan)
            if away is None or loan.target.entity_id == row.target.entity_id:
                continue
            away_end = self.now if away.end is None else away.end
            kept = []
            for start, end, open_end in segments:
                if away_end <= start or away.start >= end:
                    kept.append((start, end, open_end))
                    continue
                if start < away.start:
                    kept.append((start, away.start, False))
                if away_end < end:
                    kept.append((away_end, end, open_end))
            segments = kept
        return [Period(start, None if open_end else end) for start, end, open_end in segments]

    def direct(self, types: tuple[str, ...], source_id: str, target_id: str, *, either: bool = False) -> list[EvidenceBackedEdge]:
        ends = {(source_id, target_id), (target_id, source_id)} if either else {(source_id, target_id)}
        return [
            row for row in self.between
            if row.edge.relation_type in types and (row.source.entity_id, row.target.entity_id) in ends
        ]


@dataclass(frozen=True)
class CheckedClaim:
    answer: str
    citations: list[ChatCitation]
    status: Status
    edges: list[ReasoningEdge]


# --- Đọc mệnh đề từ câu người dùng ------------------------------------------------

_YEAR = re.compile(r"(?:18|19|20)\d{2}")
# "2010/11", "2010/2011", "2010-11": một mùa giải, đọc như năm bắt đầu mùa (vai trò "season").
_SEASON_NOTATION = re.compile(r"\b((?:19|20)\d{2})\s*([/–-])\s*(\d{4}|\d{2})\b")
_SEASON_MARK = "seasonmark"
_SKIP_BEFORE = {"năm", "nam", "mùa", "mua", "giải", "giai", "đoạn", "doan", "khoảng", "vào", "in", "the", "year"}
_ROLE_BEFORE: dict[str, YearRole] = {
    "từ": "start", "tu": "start", "since": "start", "from": "start",
    "đến": "end", "den": "end", "tới": "end", "toi": "end", "until": "end", "till": "end", "to": "end",
    "trước": "before", "before": "before", "sau": "after", "after": "after",
}
# Còn dấu: "rời" (kết thúc) khác "rồi" (đã), hai từ trùng nhau sau khi bỏ dấu.
_END_VERBS = re.compile(r"\b(?:rời|chia tay|kết thúc|leave|left|quit)\b")
_START_VERBS = re.compile(r"\b(?:gia nhập|chuyển (?:đến|tới|sang)|đến với|ký hợp đồng|bắt đầu|join(?:ed)?|signed)\b")
_RELATION_VERBS = re.compile(
    r"\b(?:đá|chơi|thi đấu|khoác áo|dẫn dắt|huấn luyện|gia nhập|chuyển|rời|ký|play(?:ed)?|manag(?:e|ed)|coach(?:ed)?)\b"
)
# Từ cuối câu hỏi: "không?", "chưa?", "phải không?" là câu hỏi, không phải phủ định.
_QUESTION_TAIL = {
    "khong", "chua", "a", "ha", "nhi", "nhe", "vay", "the", "chu", "sao", "ban", "ta", "day", "nao",
    "phai", "dung", "ak", "ah", "ko", "k", "ma",
}
_HEDGES = re.compile(
    r"\b(?:neu (?:minh |toi )?khong nham|khong nham|khong biet|khong ro|khong chac|khong chi|khong nhung)\b"
)
_REPORTED = re.compile(
    r"(?:(?:nhung|ma) )?(?:ban|bot|em|anh|chi)(?: vua| da)? (?:noi|bao|cho rang|khang dinh|tra loi)\b|you (?:said|say)\b"
)
_NEGATION = re.compile(r"\b(?:chua|khong|ko|never|not)\b")
_WHY = re.compile(r"\b(?:vi sao|tai sao|ly do|nguyen nhan|vi chuyen gi|why)\b")
_PASSIVE = re.compile(r"\b(?:duoc|bi)\b(?: \w+){0,4} (?:huan luyen|dan dat|chi dao|day)\b|\bhoc tro cua\b")
_GENERIC_NAME_WORDS = {
    "fc", "cf", "afc", "sc", "ac", "cd", "sv", "ssc", "fk", "sk", "club", "football", "de", "the", "f", "c",
}


def _season_start(match: re.Match[str]) -> str:
    start, mark, rest = int(match[1]), match[2], match[3]
    end = int(rest) if len(rest) == 4 else start // 100 * 100 + int(rest)
    return f"{_SEASON_MARK} {match[1]}" if mark == "/" or end == start + 1 else match[0]


def _tokens(text: str) -> list[tuple[str, int]]:
    """Từ (casefold, còn dấu) kèm số thứ tự mệnh đề; dấu câu ngắt mệnh đề."""
    clause, words = 0, []
    for match in re.finditer(r"\w+|[,.;:!?]+", _SEASON_NOTATION.sub(_season_start, text).casefold()):
        if match[0][0].isalnum() or match[0][0] == "_":
            words.append((match[0], clause))
        else:
            clause += 1
    return words


def _read_years(text: str, names: tuple[str, ...]) -> list[tuple[YearRole, int, int]]:
    """(vai trò, năm, vị trí từ) cho mỗi năm người dùng viết."""
    in_names = {int(year) for name in names for year in _YEAR.findall(normalize(name))}
    tokens = _tokens(text)
    found: list[tuple[YearRole, int, int]] = []
    for index, (word, clause) in enumerate(tokens):
        if not _YEAR.fullmatch(word) or int(word) in in_names:
            continue
        before = [item for item, where in tokens[max(0, index - 8):index] if where == clause]
        after = " ".join(item for item, where in tokens[index + 1:index + 9] if where == clause)
        while before and before[-1] in _SKIP_BEFORE:
            before.pop()
        previous, lead = (before[-1] if before else ""), " ".join(before)
        role: YearRole
        if previous == _SEASON_MARK:
            role = "season"
        elif previous in _ROLE_BEFORE:
            role = _ROLE_BEFORE[previous]
        elif _YEAR.fullmatch(previous) and found and found[-1][1] == int(previous):
            # "2004-2021": khoảng năm.
            found[-1] = ("start", found[-1][1], found[-1][2])
            role = "end"
        elif _END_VERBS.search(lead):
            role = "end"
        elif _START_VERBS.search(lead):
            role = "start"
        elif not _RELATION_VERBS.search(lead) and _END_VERBS.search(after):
            role = "end"  # "năm 2015 Messi rời Barcelona": năm đứng trước động từ
        elif not _RELATION_VERBS.search(lead) and _START_VERBS.search(after):
            role = "start"
        else:
            role = "during"
        found.append((role, int(word), index))
    return found


def claimed_years(text: str, names: tuple[str, ...] = ()) -> tuple[tuple[YearRole, int], ...]:
    """Năm người dùng viết và vai trò: "từ/gia nhập 2009" bắt đầu, "đến/rời 2015" kết thúc.

    Đọc trên chữ còn dấu, trong từng mệnh đề; bỏ qua số nằm trong tên ("1860 München").
    """
    return tuple((role, year) for role, year, _ in _read_years(text, names))


def is_negated(text: str) -> bool:
    """Câu khẳng định/hỏi điều phủ định ("chưa từng", "không phải", "never").

    Mệnh đề thuật lại lời bot ("bạn nói X chưa từng...") không phải điều người dùng khẳng định."""
    for clause in re.split(r"[,.!?;:]+|\b(?:nhưng|nhung|but)\b", text, flags=re.IGNORECASE):
        if _REPORTED.match(normalize(clause)):
            continue
        words = _HEDGES.sub(" ", normalize(clause)).split()
        while words and words[-1] in _QUESTION_TAIL:
            words.pop()
        if _NEGATION.search(" ".join(words)):
            return True
    return False


def _name_words(entity: EntitySummary) -> list[list[str]]:
    return [
        [word for word in normalize(name).split()
         if len(word) >= 2 and word not in _GENERIC_NAME_WORDS and not _YEAR.fullmatch(word)]
        for name in (entity.name, *entity.aliases)
    ]


def _mention(entity: EntitySummary, tokens: list[str], others: list[EntitySummary]) -> int | None:
    """Vị trí người dùng gọi thực thể này: cả tên/biệt danh trước, rồi một từ chỉ tên này có.

    "Atlético Madrid năm 2012 và Real Madrid năm 2020": "madrid" thuộc cả hai, không định vị được CLB nào."""
    names = sorted((words for words in _name_words(entity) if words), key=len, reverse=True)
    # Tên dài nhất khớp được: biệt danh "R. Madrid" (chỉ còn "madrid") không được ăn chữ của "Atlético Madrid".
    for words in names:
        spans = [index for index in range(len(tokens)) if tokens[index:index + len(words)] == words]
        if spans:
            return spans[0]
    shared = {word for other in others for words in _name_words(other) for word in words}
    own = {word for words in names for word in words}
    for words in (own - shared, own):
        found = next((index for index, token in enumerate(tokens) if token in words), None)
        if found is not None:
            return found
    return None


# Quan hệ planner chọn, quy về quan hệ kiểm chứng được theo loại các đầu.
_PERSON_CLUB = {
    "played_for": "played_for", "teammate": "played_for", "managed": "managed", "coached": "managed",
    "transferred": "transferred", "loaned": "loaned",
}
_PERSON_PERSON = {
    "teammate": "teammate", "played_for": "teammate", "coached": "coached", "managed": "coached",
    "conflict": "conflict", "assistant": "assistant", "influenced": "influenced", "agent": "agent",
}
_MEMBERSHIP = {"played_for", "managed", "transferred", "loaned"}
_TO_MARKERS = {"den", "toi", "sang", "ve", "to", "into", "join", "joined"}
_FROM_MARKERS = {"tu", "from", "roi", "left", "leave"}


def _after_marker(tokens: list[str], at: int | None, markers: set[str]) -> bool:
    return at is not None and any(word in markers for word in tokens[max(0, at - 2):at])


def make_claims(
    relation: str, entities: list[EntitySummary], text: str, *, presupposed: bool = False, shared: bool = False,
) -> tuple[Claim, ...]:
    """Các mệnh đề của truy vấn; rỗng khi các đầu không tạo thành mệnh đề kiểm được.

    Tiền đề (``presupposed``) chỉ là "người này từng ở CLB này": câu về hai người (so sánh, chung
    CLB) không ngầm định họ có quan hệ với nhau. Thứ tự và năm đọc từ câu người dùng, không từ
    thứ tự tên planner trả về.
    """
    tokens = [normalize(word) for word, _ in _tokens(text)]
    where = {
        item.entity_id: _mention(item, tokens, [other for other in entities if other is not item])
        for item in entities
    }
    by_text = sorted(entities, key=lambda item: (where[item.entity_id] is None, where[item.entity_id] or 0))
    people = [item for item in by_text if item.entity_type == "Person"]
    clubs = [item for item in by_text if item.entity_type == "Club"]
    plain = normalize(text)
    years = _read_years(text, tuple(item.name for item in entities))
    fields = {
        "negated": is_negated(text), "asks_why": bool(_WHY.search(plain)), "presupposed": presupposed,
    }

    def years_of(club: EntitySummary) -> tuple[tuple[YearRole, int], ...]:
        """Năm thuộc về CLB được nhắc gần nhất trước nó ("Barcelona năm 2010 và PSG năm 2022")."""
        placed = [(where[item.entity_id], item.entity_id) for item in clubs if where[item.entity_id] is not None]
        if len(placed) < 2:
            return tuple((role, year) for role, year, _ in years)
        owner = lambda at: max(
            (spot for spot in placed if spot[0] < at), default=min(placed), key=lambda spot: spot[0],
        )[1]
        return tuple((role, year) for role, year, at in years if owner(at) == club.entity_id)

    if len(people) == 1 and clubs and (kind := _PERSON_CLUB.get(relation)):
        if len(clubs) == 1:
            return (Claim(people[0], kind, clubs[0], years=years_of(clubs[0]), **fields),)
        if kind in {"transferred", "loaned"}:
            # "X được cho mượn từ Y sang Z": Z là nơi đến; Y chỉ là nơi X từng đá. Nơi đến đọc từ
            # "đến/sang/tới" trước tên CLB, không có thì là CLB nhắc sau cùng.
            marked = [club for club in clubs if _after_marker(tokens, where[club.entity_id], _TO_MARKERS)]
            unmarked = [
                club for club in clubs if not _after_marker(tokens, where[club.entity_id], _FROM_MARKERS)
            ]
            destination = (marked or unmarked or clubs)[-1]
            origins = [club for club in clubs if club is not destination]
            return (
                Claim(people[0], kind, destination, years=years_of(destination), **fields),
                *(Claim(people[0], "played_for", club, years=years_of(club), **fields) for club in origins),
            )
        return tuple(Claim(people[0], kind, club, years=years_of(club), **fields) for club in clubs)
    if presupposed or len(people) != 2 or len(clubs) > 1:
        return ()
    all_years = tuple((role, year) for role, year, _ in years)
    if shared and not clubs and relation in {"played_for", "any"}:
        # "X và Y từng chung CLB nào chưa?": cùng từng đá cho một CLB, không cần cùng lúc.
        return (Claim(people[0], "shared_club", people[1], years=all_years, **fields),)
    if clubs and relation in _MEMBERSHIP:
        # "X và Y có đều từng đá cho Z không?": hai mệnh đề thành viên, không phải đồng đội.
        return tuple(
            Claim(person, _PERSON_CLUB[relation], clubs[0], years=all_years, **fields) for person in people
        )
    kind = _PERSON_PERSON.get(relation)
    if kind is None:
        return ()
    first, second = people
    if kind == "coached" and _PASSIVE.search(plain):
        first, second = second, first  # "X được Y huấn luyện": người được hỏi là HLV là Y
    return (Claim(first, kind, second, (clubs or [None])[0], years=all_years, **fields),)


# --- Chiến lược kiểm chứng ----------------------------------------------------------

def _period(row: EvidenceBackedEdge) -> Period | None:
    """Giai đoạn của cạnh: năm bắt đầu/kết thúc, hoặc các mùa ghi trên cạnh ("2023/24")."""
    start, end = row.edge.start_year, row.edge.end_year
    if start is None and (seasons := [int(season[:4]) for season in row.edge.seasons if _YEAR.match(season)]):
        start, end = min(seasons), max(seasons) + 1
    if start is None or (end is not None and end < start):
        return None
    return Period(start, end)


def _with_years(
    claim: Claim, links: list[Link], now: int, *, complete: bool, derived: bool = False,
) -> Verdict:
    """Năm người dùng nêu khớp một giai đoạn có năm. Cạnh không ghi năm chỉ được tính khi bảng sự
    nghiệp thiếu (khi đó năm không loại trừ được)."""
    dated = [link for link in links if link.period]
    undated = [link for link in links if not link.period]
    if not claim.years:
        return Confirmed(tuple(dated or links[:1]), derived=derived)
    fitting = [
        link for link in dated if all(link.period.covers(role, year, now) for role, year in claim.years)
    ]
    if fitting:
        return Confirmed(tuple(fitting), derived=derived)
    if dated and (complete or not undated):
        return WrongTime(tuple(dated))
    return Confirmed(tuple(undated[:1]), derived=derived, years_unchecked=True)


def _membership(types: tuple[str, ...]) -> Callable[[Claim, Facts], Verdict]:
    """Người → CLB (đá cho, dẫn dắt): "không" chỉ khi bảng sự nghiệp có mà CLB không nằm trong."""

    def check(claim: Claim, facts: Facts) -> Verdict:
        known = facts.spells(claim.subject.entity_id, types)
        complete = facts.complete(claim.subject.entity_id, types)
        hits = [row for row in known if row.target.entity_id == claim.object.entity_id]
        if hits:
            links = [
                Link((row,), period, claim.object) for row in hits for period in (facts.presence(row) or [_period(row)])
            ]
            return _with_years(claim, links, facts.now, complete=complete)
        return Contradicted(tuple(known)) if complete else Unknown(tuple(known))

    return check


def _overlaps(
    first: list[EvidenceBackedEdge], second: list[EvidenceBackedEdge], club_id: str | None, facts: Facts,
) -> tuple[list[Link], list[Link]]:
    """Giai đoạn hai người cùng ở một CLB: (trùng hơn một năm, chỉ trùng năm biên / không rõ năm).

    Năm theo mùa: "2003–2009" là các mùa bắt đầu từ 2003 đến 2008, nên hai giai đoạn chỉ chung năm
    biên (người này rời đi, người kia đến cùng năm) là "có thể", không phải "có"."""
    now = facts.now
    confirmed: dict[str, list[Link]] = {}
    possible: dict[str, list[Link]] = {}
    dated = {(row.source.entity_id, row.target.entity_id) for row in (*first, *second) if _period(row)}
    for left in first:
        for right in second:
            club = left.target
            if club.entity_id != right.target.entity_id or (club_id and club.entity_id != club_id):
                continue
            if _period(left) and _period(right):
                for a in facts.presence(left):
                    for b in facts.presence(right):
                        start = max(a.start, b.start)
                        end = min(now if a.end is None else a.end, now if b.end is None else b.end)
                        period = Period(start, None if a.end is None and b.end is None else end)
                        if start < end:
                            confirmed.setdefault(club.entity_id, []).append(Link((left, right), period, club))
                        elif start == end:
                            possible.setdefault(club.entity_id, []).append(Link((left, right), period, club))
            elif not all((row.source.entity_id, club.entity_id) in dated for row in (left, right)):
                # Một người chỉ có cạnh không ghi năm ở CLB này: cùng CLB nhưng không rõ cùng lúc.
                possible.setdefault(club.entity_id, []).append(Link((left, right), None, club))
    sure = [link for links in confirmed.values() for link in links]
    unsure = [link for key, links in possible.items() if key not in confirmed for link in links[:1]]
    return sure, unsure


def _scoped(rows: list[EvidenceBackedEdge], claim: Claim) -> list[EvidenceBackedEdge]:
    return [row for row in rows if not claim.club or row.context_club_id in {None, claim.club.entity_id}]


def _teammate(claim: Claim, facts: Facts) -> Verdict:
    a, b = claim.subject.entity_id, claim.object.entity_id
    club_id = claim.club.entity_id if claim.club else None
    sure, unsure = _overlaps(facts.spells(a, PLAYING), facts.spells(b, PLAYING), club_id, facts)
    if sure:
        return _with_years(claim, sure, facts.now, complete=True, derived=True)
    if direct := _scoped(facts.direct(("TEAMMATE_OF",), a, b, either=True), claim):
        return _with_years(claim, [Link((row,), _period(row)) for row in direct], facts.now, complete=False)
    if unsure:
        return Possible(tuple(unsure))
    if facts.complete(a, PLAYING) and facts.complete(b, PLAYING):
        return Contradicted()
    return Unknown()


def _coached(claim: Claim, facts: Facts) -> Verdict:
    """HLV → cầu thủ. Ai là HLV đọc từ dữ liệu (người có bảng dẫn dắt), không từ thứ tự tên."""
    a, b = claim.subject.entity_id, claim.object.entity_id
    club_id = claim.club.entity_id if claim.club else None
    roles = [(manager, player) for manager, player in ((a, b), (b, a)) if facts.spells(manager, MANAGING)]
    sure: list[Link] = []
    unsure: list[Link] = []
    for manager, player in roles:
        found, maybe = _overlaps(facts.spells(manager, MANAGING), facts.spells(player, PLAYING), club_id, facts)
        sure += found
        unsure += maybe
    if sure:
        return _with_years(claim, sure, facts.now, complete=True, derived=True)
    if direct := _scoped(facts.direct(("COACHED_PLAYER",), a, b, either=True), claim):
        return _with_years(claim, [Link((row,), _period(row)) for row in direct], facts.now, complete=False)
    if unsure:
        return Possible(tuple(unsure))
    if roles and all(facts.complete(m, MANAGING) and facts.complete(p, PLAYING) for m, p in roles):
        return Contradicted()
    return Unknown()


def _shared_club(claim: Claim, facts: Facts) -> Verdict:
    """Hai người từng đá cho cùng một CLB, ở bất kỳ thời điểm nào."""
    a, b = claim.subject.entity_id, claim.object.entity_id

    def spells(person: str) -> list[EvidenceBackedEdge]:
        rows = facts.spells(person, PLAYING)
        if not claim.years:
            return rows
        # "Sau năm 2018, X và Y có chung CLB nào?": chỉ tính giai đoạn thỏa mốc năm.
        return [
            row for row in rows
            if any(all(period.covers(role, year, facts.now) for role, year in claim.years)
                   for period in facts.presence(row))
        ]

    first, second = spells(a), spells(b)
    links = []
    for club_id in dict.fromkeys(row.target.entity_id for row in first):
        theirs = [row for row in second if row.target.entity_id == club_id]
        if theirs:
            ours = [row for row in first if row.target.entity_id == club_id]
            links.append(Link((*ours, *theirs), None, ours[0].target))
    if links:
        return Confirmed(tuple(links))
    if facts.complete(a, PLAYING) and facts.complete(b, PLAYING):
        return Contradicted()
    return Unknown()


def _move(edge_type: str) -> Callable[[Claim, Facts], Verdict]:
    """Chuyển nhượng / cho mượn: có cạnh thì đúng; chưa từng đá cho CLB đó thì chắc chắn sai."""
    played = _membership(PLAYING)

    def check(claim: Claim, facts: Facts) -> Verdict:
        rows = facts.direct((edge_type,), claim.subject.entity_id, claim.object.entity_id)
        if rows:
            links = [Link((row,), _period(row), claim.object) for row in rows]
            if claim.years and not any(link.period for link in links):
                # Cạnh chuyển nhượng không ghi năm: năm đến CLB là năm bắt đầu giai đoạn thi đấu ở đó.
                spells = [
                    row for row in facts.spells(claim.subject.entity_id, PLAYING)
                    if row.target.entity_id == claim.object.entity_id and _period(row)
                ]
                links = [Link((rows[0], spell), _period(spell), claim.object) for spell in spells] or links
            return _with_years(claim, links, facts.now, complete=False)
        verdict = played(claim, facts)
        return verdict if isinstance(verdict, Contradicted) else Unknown()

    return check


def _direct(edge_types: tuple[str, ...]) -> Callable[[Claim, Facts], Verdict]:
    """Quan hệ chỉ có khi được ghi rõ (mâu thuẫn, trợ lý...): thiếu cạnh không có nghĩa là không."""

    def check(claim: Claim, facts: Facts) -> Verdict:
        rows = facts.direct(edge_types, claim.subject.entity_id, claim.object.entity_id, either=True)
        return Confirmed(tuple(Link((row,), None) for row in rows)) if rows else Unknown()

    return check


STRATEGIES: dict[str, Callable[[Claim, Facts], Verdict]] = {
    "played_for": _membership(PLAYING),
    "managed": _membership(MANAGING),
    "teammate": _teammate,
    "coached": _coached,
    "shared_club": _shared_club,
    "transferred": _move("TRANSFERRED_TO"),
    "loaned": _move("LOANED_TO"),
    "conflict": _direct(("CONFLICTED_WITH",)),
    "assistant": _direct(("ASSISTANT_TO",)),
    "influenced": _direct(("TACTICALLY_INFLUENCED_BY",)),
    "agent": _direct(("REPRESENTED_BY", "BROKERED_TRANSFER")),
}
# Khi mệnh đề sai hoặc chưa kiểm được, quan hệ thật giữa hai đầu thường là quan hệ "bên cạnh" này.
ALTERNATIVES = {
    "played_for": "managed", "managed": "played_for", "teammate": "coached", "coached": "teammate",
}


class _Refs:
    """Đánh số nguồn; ghi lại khi một dẫn chứng không còn chỗ (khi đó không được báo đủ nguồn)."""

    def __init__(self, limit: int) -> None:
        self.citations = Citations(limit)
        self.complete = True

    def __call__(self, rows: list[EvidenceBackedEdge]) -> str:
        numbers = set()
        for row in rows:
            number = self.citations.add(row)
            if number is None:
                self.complete = False
            else:
                numbers.add(number)
        return f" [{', '.join(map(str, sorted(numbers)))}]" if numbers else ""


def check_claims(
    repo: Neo4jChatRepository, claims: tuple[Claim, ...], *, max_citations: int,
) -> CheckedClaim | None:
    """None khi mọi tiền đề đều đúng (hoặc chưa kiểm được): câu hỏi được trả lời như thường."""
    people = list(dict.fromkeys(
        item.entity_id for claim in claims for item in (claim.subject, claim.object) if item.entity_type == "Person"
    ))
    ends = list(dict.fromkeys(item.entity_id for claim in claims for item in (claim.subject, claim.object)))
    created = str(repo.snapshot_created_at or "")[:4]
    facts = Facts(
        clubs=tuple(
            row for row in repo.club_edges(people, PLAYING + MANAGING) if not is_season_title(row.target.name)
        ),
        between=tuple(repo.context_edges(
            ends, [], limit=50, require_evidence=True, relation_types=set(), include_neighbors=False,
        )),
        now=int(created) if created.isdigit() else date.today().year,
    )
    verdicts = [(claim, STRATEGIES[claim.relation](claim, facts)) for claim in claims]
    if all(claim.presupposed for claim in claims):
        verdicts = [item for item in verdicts if isinstance(item[1], (Contradicted, WrongTime))][:1]
        if not verdicts:
            return None
    refs = _Refs(max_citations)
    answer = " ".join(_render(claim, verdict, facts, refs) for claim, verdict in verdicts)
    # Tên kết thúc bằng dấu chấm ("Manchester United F.C.") đứng cuối câu.
    answer = re.sub(r"\.\.(?=\s|$)", ".", answer)
    weakest = [_status(verdict, bool(refs.citations.items)) for _, verdict in verdicts]
    status: Status = next(
        (level for level in ("insufficient_evidence", "partially_grounded") if level in weakest), "fully_grounded",
    )
    if status == "fully_grounded" and not refs.complete:
        status = "partially_grounded"
    return CheckedClaim(answer, refs.citations.items, status, refs.citations.edges)


def _status(verdict: Verdict, cited: bool) -> Status:
    if isinstance(verdict, Confirmed) and verdict.years_unchecked:
        return "partially_grounded"
    if isinstance(verdict, (Confirmed, WrongTime)) or (isinstance(verdict, Contradicted) and verdict.known):
        return "fully_grounded"
    if isinstance(verdict, Unknown) and not cited:
        return "insufficient_evidence"
    return "partially_grounded"


# --- Viết câu trả lời ---------------------------------------------------------------

_VERB = {
    "played_for": "đá cho", "managed": "dẫn dắt", "transferred": "chuyển đến", "loaned": "được cho mượn tới",
    "conflict": "có mâu thuẫn với", "assistant": "làm trợ lý cho", "influenced": "chịu ảnh hưởng chiến thuật từ",
    "agent": "có quan hệ người đại diện với",
}
NO_REASONS = "Đồ thị không lưu lý do hay diễn biến của sự kiện."
MAX_LISTED = 8


def _claimed(years: tuple[tuple[YearRole, int], ...]) -> str:
    words = {"start": "từ năm", "end": "đến năm", "during": "năm", "before": "trước năm", "after": "sau năm"}
    return " ".join(
        f"mùa {year}/{(year + 1) % 100:02d}" if role == "season" else f"{words[role]} {year}" for role, year in years
    )


def _periods(links: tuple[Link, ...]) -> str:
    dated = sorted((link for link in links if link.period), key=lambda link: link.period.start)
    return ", ".join(dict.fromkeys(link.period.label() for link in dated))


def _lead(claim: Claim, verdict: Verdict) -> str | None:
    match verdict:
        case Confirmed(links=links) if claim.relation == "coached" and (
            links[0].rows[0].source.entity_id != claim.subject.entity_id
        ):
            return "Ngược lại"  # người được hỏi là HLV thực ra là cầu thủ
        case Confirmed(years_unchecked=True):
            return "Chưa chắc chắn"
        case Confirmed():
            return "Không đúng" if claim.negated else (None if claim.asks_why else "Có")
        case Contradicted():
            return "Thực ra" if claim.presupposed else "Đúng" if claim.negated else "Không"
        case WrongTime():
            # "Có đúng là X chưa từng đá cho Y năm 2000?": sai năm nghĩa là câu phủ định đúng.
            return "Thực ra" if claim.presupposed else "Đúng" if claim.negated else "Chưa chính xác"
        case Possible():
            return "Chưa chắc chắn"
    return None


def _render(claim: Claim, verdict: Verdict, facts: Facts, refs: _Refs) -> str:
    body = _body(claim, verdict, refs)
    lead = _lead(claim, verdict)
    parts = [f"{lead}, {body}" if lead else body[:1].upper() + body[1:]]
    if isinstance(verdict, (Contradicted, Unknown)) and (other := ALTERNATIVES.get(claim.relation)):
        side = Claim(claim.subject, other, claim.object, claim.club)
        found = STRATEGIES[other](side, facts)
        if isinstance(found, Confirmed):
            parts.append("Tuy vậy, " + _body(side, found, refs))
    if claim.asks_why and not isinstance(verdict, Contradicted):
        parts.append(NO_REASONS)
    return " ".join(parts)


def _body(claim: Claim, verdict: Verdict, refs: _Refs) -> str:
    x, y = claim.subject.name, claim.object.name
    if claim.relation == "teammate":
        return _teammate_text(x, y, claim, verdict, refs)
    if claim.relation == "coached":
        return _coached_text(x, y, claim, verdict, refs)
    if claim.relation == "shared_club":
        return _shared_text(x, y, claim, verdict, refs)
    verb = _VERB[claim.relation]
    match verdict:
        case Confirmed(links=links):
            periods = _periods(links)
            text = f"{x} đã {verb} {y}{f' ({periods})' if periods else ''}{refs(_rows(links))}."
            if verdict.years_unchecked:
                text += f" Đồ thị không ghi năm nên mình chưa kiểm tra được mốc {_claimed(claim.years)}."
            return text
        case WrongTime(links=links):
            verb = "đá cho" if claim.relation == "transferred" else verb
            return f"{x} {verb} {y} giai đoạn {_periods(links)}{refs(_rows(links))}, không phải {_claimed(claim.years)}."
        case Contradicted(known=known):
            # Chuyển nhượng / cho mượn bị bác vì X chưa từng đá cho Y: danh sách là các CLB X đã đá cho.
            verb = "đá cho" if claim.relation in {"transferred", "loaned"} else verb
            return f"theo dữ liệu đồ thị, {x} chưa từng {verb} {y}. {x} đã {verb}: {_club_list(known, refs)}."
        case Unknown(known=known) if known:
            return (
                f"đồ thị không ghi nhận {x} {verb} {y}, nhưng đồ thị chưa có bảng sự nghiệp đầy đủ của {x} "
                "nên mình chưa khẳng định được."
            )
    if claim.relation in {"played_for", "managed"}:
        return f"đồ thị chưa có dữ liệu về các CLB {x} từng {verb}, nên mình chưa kiểm chứng được."
    return f"đồ thị không ghi nhận {x} {verb} {y}, nên mình không khẳng định được."


def _rows(links: tuple[Link, ...]) -> list[EvidenceBackedEdge]:
    return [row for link in links for row in link.rows]


def _club_list(rows: tuple[EvidenceBackedEdge, ...], refs: _Refs) -> str:
    by_club: dict[str, list[EvidenceBackedEdge]] = {}
    for row in sorted(rows, key=lambda row: (row.edge.start_year is None, row.edge.start_year or 0)):
        by_club.setdefault(row.target.entity_id, []).append(row)
    items = []
    for club_rows in list(by_club.values())[:MAX_LISTED]:
        periods = _periods(tuple(Link((row,), _period(row)) for row in club_rows))
        items.append(f"{club_rows[0].target.name}{f' ({periods})' if periods else ''}{refs(club_rows[:1])}")
    more = len(by_club) - MAX_LISTED
    return ", ".join(items) + (f" và {more} CLB khác" if more > 0 else "")


def _overlap_lines(links: tuple[Link, ...], refs: _Refs) -> str:
    """"ở CLB giai đoạn ..." cho giai đoạn suy ra; cạnh trực tiếp (không có CLB) chỉ ghi giai đoạn."""
    placed = [link for link in links if link.club and link.period]
    if not placed:
        periods = _periods(links)
        return f"{f'giai đoạn {periods}' if periods else ''}{refs(_rows(links))}".strip()
    return "; ".join(f"ở {link.club.name} giai đoạn {link.period.label()}{refs(list(link.rows))}" for link in placed)


def _unsure_lines(first: str, second: str, links: tuple[Link, ...], refs: _Refs) -> str:
    lines = []
    for link in links:
        cited = refs(list(link.rows))
        if link.period:
            lines.append(
                f"{first} và {second} chỉ cùng được ghi nhận ở {link.club.name} trong năm "
                f"{link.period.start}{cited}, có thể một người đã rời đi trước khi người kia đến"
            )
        else:
            lines.append(
                f"{first} và {second} đều từng ở {link.club.name}{cited} nhưng đồ thị không ghi năm "
                "để biết có cùng thời điểm không"
            )
    return "; ".join(lines) + "."


def _teammate_text(x: str, y: str, claim: Claim, verdict: Verdict, refs: _Refs) -> str:
    scope = f" ở {claim.club.name}" if claim.club else ""
    match verdict:
        case Confirmed(links=links, derived=False):
            return f"{x} và {y} là đồng đội{scope}{refs(_rows(links))}."
        case Confirmed(links=links):
            text = f"{x} và {y} là đồng đội {_overlap_lines(links, refs)}"
            return text + " (suy ra từ thời gian cả hai cùng thi đấu cho CLB này)."
        case WrongTime(links=links):
            return f"{x} và {y} là đồng đội {_overlap_lines(links, refs)}, không phải {_claimed(claim.years)}."
        case Possible(links=links):
            return _unsure_lines(x, y, links, refs)
        case Contradicted():
            where = f" cho {claim.club.name}" if claim.club else " ở một CLB"
            return f"theo bảng sự nghiệp trong đồ thị, {x} và {y} chưa từng cùng thời gian thi đấu{where}."
    return f"đồ thị chưa có đủ năm thi đấu của {x} và {y} để kiểm tra họ có là đồng đội không."


def _shared_text(x: str, y: str, claim: Claim, verdict: Verdict, refs: _Refs) -> str:
    match verdict:
        case Confirmed(links=links):
            items = []
            for link in links:
                spans = [
                    f"{name} {periods}"
                    for name, side in ((x, claim.subject), (y, claim.object))
                    if (periods := _periods(tuple(
                        Link((row,), _period(row)) for row in link.rows if row.source.entity_id == side.entity_id
                    )))
                ]
                detail = f" ({'; '.join(spans)})" if spans else ""
                # Mỗi người một nguồn: cạnh đầu tiên của từng người ở CLB này.
                firsts = [next(row for row in link.rows if row.source.entity_id == side.entity_id)
                          for side in (claim.subject, claim.object)]
                items.append(f"{link.club.name}{detail}{refs(firsts)}")
            return f"{x} và {y} đều từng đá cho: {', '.join(items)}."
        case Contradicted():
            when = f" {_claimed(claim.years)}" if claim.years else ""
            return f"theo bảng sự nghiệp trong đồ thị, {x} và {y} chưa từng đá cho cùng một CLB{when}."
    return f"đồ thị chưa có đủ bảng sự nghiệp của {x} và {y} để kiểm tra."


def _coached_text(x: str, y: str, claim: Claim, verdict: Verdict, refs: _Refs) -> str:
    match verdict:
        case Confirmed(links=links, derived=False):
            row = links[0].rows[0]
            return f"{row.source.name} từng huấn luyện {row.target.name}{refs(_rows(links))}."
        case Confirmed(links=links) | WrongTime(links=links):
            manager, player = links[0].rows[0].source.name, links[0].rows[1].source.name
            text = f"{manager} dẫn dắt {player} {_overlap_lines(links, refs)}"
            if isinstance(verdict, WrongTime):
                return f"{text}, không phải {_claimed(claim.years)}."
            return f"{text} (suy ra từ thời gian {manager} làm HLV và {player} thi đấu ở CLB này)."
        case Possible(links=links):
            return _unsure_lines(links[0].rows[0].source.name, links[0].rows[1].source.name, links, refs)
        case Contradicted():
            scope = f" ở {claim.club.name}" if claim.club else ""
            return (
                f"theo bảng sự nghiệp trong đồ thị, {x} và {y} chưa từng ở cùng một CLB trong vai HLV và "
                f"cầu thủ{scope}."
            )
    return f"đồ thị chưa có đủ dữ liệu làm HLV và thi đấu của {x} và {y} để kiểm tra."
