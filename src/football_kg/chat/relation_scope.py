from __future__ import annotations

from dataclasses import dataclass

from football_kg.chat.entity_resolution import contains_phrase, normalize


@dataclass(frozen=True)
class RelationScope:
    years: tuple[int | None, int | None] | None
    country: tuple[str, ...]
    result_limit: int | None
    shared: bool
    needs_neighbors: bool
    time_question: bool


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
