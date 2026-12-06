from __future__ import annotations

import re
from dataclasses import dataclass

from football_kg.chat.entity_resolution import contains_phrase, normalize


COUNTRY_CUES = {
    "anh": ("england", "english club", "english team"),
    "y": ("italy", "italian club", "italian team", "serie a"),
    "duc": ("germany", "german club", "german team", "bundesliga"),
    "phap": ("france", "french club", "french team", "ligue 1"),
    "my": ("united states", "american club", "american team", "major league soccer"),
    "hy lap": ("greece", "greek club", "greek team"),
    "brazil": ("brazil", "brazilian club", "brazilian team"),
    "tay ban nha": ("spain", "spanish club", "spanish team", "la liga"),
    "saudi arabia": ("saudi arabia", "saudi club", "saudi pro league"),
}


@dataclass(frozen=True)
class RelationScope:
    years: tuple[int | None, int | None] | None
    country: tuple[str, ...]
    result_limit: int | None
    shared: bool
    needs_neighbors: bool
    time_question: bool


def relation_scope(question: str, count: int, *, has_relations: bool) -> RelationScope:
    text = normalize(question)
    years = None
    bounded = re.search(r"\b(?:(?:giai doan|tu nam|tu|thanh) )?((?:19|20)\d{2}) (?:den )?((?:19|20)\d{2})\b", text)
    relative = re.search(r"\b(sau|truoc) (?:nam )?((?:19|20)\d{2})\b", text)
    if bounded:
        years = tuple(sorted(map(int, bounded.groups())))
    elif relative:
        year = int(relative[2])
        years = (year + 1, None) if relative[1] == "sau" else (None, year - 1)
    country_match = re.search(
        rf"\b(?:o|tai|ben|doi|clb) ({'|'.join(sorted(COUNTRY_CUES, key=len, reverse=True))})\b",
        text,
    )
    count_match = re.search(r"\b(mot|hai|ba|bon|nam|[1-9]) (?:doi|clb|nguoi|vi du)\b", text)
    limit = None
    if count_match:
        words = {"mot": 1, "hai": 2, "ba": 3, "bon": 4, "nam": 5}
        limit = int(count_match[1]) if count_match[1].isdigit() else words[count_match[1]]
    shared = count == 2 and has_relations and bool(re.search(
        r"\b(?:diem chung|ca hai deu|ca .+ lan|cung (?:clb|doi|tung)|ai con tung choi cung)\b",
        text,
    ))
    time_question = bool(re.search(r"\b(?:khi nao|nam nao|trung mua|cung mot nam|giai doan nao)\b", text))
    neighbors = has_relations and bool(
        country_match or re.search(r"\b(?:chuyen tu|dem cho muon|truoc khi toi)\b", text)
    )
    return RelationScope(
        years=years, country=COUNTRY_CUES[country_match[1]] if country_match else (),
        result_limit=limit, shared=shared, needs_neighbors=neighbors, time_question=time_question,
    )


def supports_country(country: str | None, names: list[str], sentences: list[str], cues: tuple[str, ...]) -> bool:
    if country and any(contains_phrase(normalize(country), cue) for cue in cues):
        return True
    # Require the country and club in the same evidence sentence.
    labels = {label for name in names if len(label := normalize(name)) >= 4}
    return any(
        any(contains_phrase(normalized, label) for label in labels)
        and any(contains_phrase(normalized, cue) for cue in cues)
        for normalized in map(normalize, sentences)
    )
