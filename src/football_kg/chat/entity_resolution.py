from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from itertools import pairwise
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from football_kg.chat.neo4j_repository import RetrievedEntity


def normalize(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold().replace("đ", "d"))
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(re.findall(r"[a-z0-9]+", plain))


def contains_phrase(text: str, phrase: str) -> bool:
    return f" {phrase} " in f" {text} "


def is_season_title(name: str) -> bool:
    return bool(re.match(r"^\d{4}\s+\d{2,4}\s+.+\s+season$", normalize(name)))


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
