from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from itertools import pairwise
from typing import TYPE_CHECKING, Sequence

if TYPE_CHECKING:
    from football_kg.chat.neo4j_repository import RetrievedEntity
    from football_kg.config import ChatRetrievalSection


def normalize(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold().replace("đ", "d"))
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(re.findall(r"[a-z0-9]+", plain))


def contains_phrase(text: str, phrase: str) -> bool:
    return f" {phrase} " in f" {text} "


def is_season_title(name: str) -> bool:
    return bool(re.match(r"^\d{4}\s+\d{2,4}\s+.+\s+season$", normalize(name)))


# Đo trên snapshot 44f8ed7df757859b: Henry (3.0×), Rooney (2.8×), Real (2.8×) chọn được ngay;
# Ronaldo (2.0×), Milan và Manchester (1.0×) ngang nhau nên vẫn hỏi lại người dùng.
DOMINANCE_RATIO = 2.5


def _pagerank(entity: RetrievedEntity) -> float:
    return float(entity.metrics.get("pagerank") or 0.0)


def by_prominence(candidates: Sequence[RetrievedEntity]) -> list[RetrievedEntity]:
    return sorted(candidates, key=_pagerank, reverse=True)


def dominant_candidate(candidates: Sequence[RetrievedEntity]) -> RetrievedEntity | None:
    """Ứng viên có PageRank vượt trội các ứng viên trùng tên; None nghĩa là phải hỏi lại."""
    if len(candidates) == 1:
        return candidates[0]
    top, runner_up = by_prominence(candidates)[:2]
    if _pagerank(top) > 0 and _pagerank(top) >= DOMINANCE_RATIO * _pagerank(runner_up):
        return top
    return None


@dataclass(frozen=True)
class NameMatch:
    start: int
    end: int
    mention: str
    candidates: tuple[RetrievedEntity, ...]


class EntityNameIndex:
    def __init__(self, entities: list[RetrievedEntity]) -> None:
        self.by_id = {entity.summary.entity_id: entity for entity in entities}
        self.names: dict[str, dict[str, RetrievedEntity]] = defaultdict(dict)
        self.canonical: dict[str, set[str]] = defaultdict(set)
        self.fragments: dict[str, dict[str, RetrievedEntity]] = defaultdict(dict)
        self.bigrams: dict[tuple[str, str], set[str]] = defaultdict(set)
        self.tokens: dict[str, dict[str, RetrievedEntity]] = defaultdict(dict)
        for entity in entities:
            summary = entity.summary
            labels = {summary.name, summary.canonical_title or ""}
            for label in labels:
                if label:
                    self.canonical[normalize(label)].add(summary.entity_id)
            if not is_season_title(summary.name):
                labels.update(summary.aliases)
                words = normalize(summary.name.split(" (", 1)[0]).split()
                for start in range(len(words)):
                    for end in range(start + 1, min(len(words), start + 3) + 1):
                        fragment = " ".join(words[start:end])
                        if len(fragment) >= 5:
                            self.fragments[fragment][summary.entity_id] = entity
            for raw in labels:
                name = normalize(raw)
                if not name:
                    continue
                self.names[name][summary.entity_id] = entity
                for term in name.split():
                    self.tokens[term][summary.entity_id] = entity
        self.max_words = max((len(name.split()) for name in self.names), default=0)
        for name in self.names.keys() | self.tokens.keys():
            for bigram in set(pairwise(name)):
                self.bigrams[bigram].add(name)

    def exact_spans(
        self,
        words: list[str],
        *,
        min_length: int,
        ignored: set[str],
        aliases: dict[str, str] | None = None,
        allow_fragments: bool = False,
    ) -> list[NameMatch]:
        matches = []
        width = max(self.max_words, max((len(value.split()) for value in aliases or {}), default=0))
        start = 0
        while start < len(words):
            for end in range(min(len(words), start + width), start, -1):
                mention = " ".join(words[start:end])
                if len(mention) < min_length or mention in ignored:
                    continue
                exact = self.exact_names(mention, aliases, allow_fragments=allow_fragments)
                if exact:
                    matches.append(NameMatch(start, end, mention, exact))
                    start = end
                    break
            else:
                start += 1
        return matches

    def exact_names(
        self,
        mention: str,
        aliases: dict[str, str] | None = None,
        *,
        allow_fragments: bool = False,
    ) -> tuple[RetrievedEntity, ...]:
        preferred = self.by_id.get((aliases or {}).get(mention, ""))
        if preferred is not None:
            return (preferred,)
        if exact := self.names.get(mention):
            return self._sorted(exact)
        fragment = self.fragments.get(mention)
        if allow_fragments and fragment and len(fragment) == 1:
            return self._sorted(fragment)
        return ()

    def display_name_fragments(
        self, mention: str, *, allow_short: bool = False,
    ) -> tuple[RetrievedEntity, ...]:
        if allow_short and len(mention) == 4:
            return self._sorted({
                identifier: item for identifier, item in self.tokens.get(mention, {}).items()
                if contains_phrase(normalize(item.summary.name), mention)
            })
        return self._sorted(self.fragments.get(mention, {}))

    @staticmethod
    def _sorted(entities: dict[str, RetrievedEntity]) -> tuple[RetrievedEntity, ...]:
        return tuple(
            sorted(
                entities.values(),
                key=lambda item: (
                    item.summary.name.casefold(),
                    item.summary.entity_id,
                ),
            )
        )

    def close_names(self, mention: str) -> tuple[RetrievedEntity, ...]:
        if exact := self.names.get(mention):
            return self._sorted(exact)
        if len(mention) >= 5 and (partial := self.tokens.get(mention)):
            return self._sorted(partial)
        letter_count = len(mention.replace(" ", ""))
        if letter_count < 4:
            return ()
        threshold = 0.85 if letter_count == 4 else 0.83
        possible = set().union(*(self.bigrams.get(pair, ()) for pair in set(pairwise(mention))))
        scores: dict[str, tuple[float, RetrievedEntity]] = {}
        for name in possible:
            if abs(len(name) - len(mention)) > 2 or len(name.split()) != len(mention.split()):
                continue
            score = SequenceMatcher(None, mention, name, autojunk=False).ratio()
            if score < threshold:
                continue
            candidates = self.names.get(name)
            if candidates is None:
                # A matching fragment of someone else's name is weaker than a full alias.
                candidates = self.tokens[name]
                score -= 0.08
            for identifier, entity in candidates.items():
                adjusted = score
                if name in self.names and identifier not in self.canonical[name]:
                    adjusted -= 0.075
                if identifier not in scores or adjusted > scores[identifier][0]:
                    scores[identifier] = (adjusted, entity)
        if not scores:
            return ()
        ranked = sorted(
            scores.values(),
            key=lambda item: (
                -item[0],
                item[1].summary.name.casefold(),
                item[1].summary.entity_id,
            ),
        )
        best = ranked[0][0]
        return tuple(entity for score, entity in ranked if score >= best - 0.06)


def _rule_name_matches(
    question: str,
    index: EntityNameIndex,
    settings: ChatRetrievalSection,
    *,
    fuzzy: bool,
) -> list[NameMatch]:
    words = normalize(question).split()
    ignore = {normalize(item) for item in settings.stopwords | set(settings.query_expansions)}
    matches = index.exact_spans(
        words, min_length=settings.min_token_length, ignored=ignore,
        aliases=settings.entity_aliases, allow_fragments=True,
    )
    if not fuzzy:
        return matches

    occupied = {i for match in matches for i in range(match.start, match.end)}
    terms = (
        settings.general_relation_terms
        | settings.follow_up_terms
        | {term for intent in settings.relation_intents.values() for term in intent.terms}
    )
    for phrase in terms:
        parts = normalize(phrase).split()
        for start in range(len(words) - len(parts) + 1):
            if words[start : start + len(parts)] == parts:
                occupied.update(range(start, start + len(parts)))

    start = 0
    while start < len(words):
        if start in occupied or words[start] in ignore or words[start].isdigit():
            start += 1
            continue
        end = start + 1
        while (
            end < len(words)
            and end not in occupied
            and words[end] not in ignore
            and not words[end].isdigit()
        ):
            end += 1
        if end - start <= 4:
            mention = " ".join(words[start:end])
            candidates = index.close_names(mention)
            if candidates:
                neighbor = next((item for item in matches if item.end == start), None)
                if neighbor and len(neighbor.candidates) == 1:
                    joined_mention = " ".join(words[neighbor.start:end])
                    combined = index.close_names(joined_mention)
                    if combined == neighbor.candidates:
                        matches[matches.index(neighbor)] = NameMatch(
                            neighbor.start, end, joined_mention, combined,
                        )
                        start = end
                        continue
                matches.append(NameMatch(start, end, mention, candidates))
        start = end
    return sorted(matches, key=lambda match: match.start)
