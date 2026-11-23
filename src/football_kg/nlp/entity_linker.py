from dataclasses import dataclass
import re
from typing import Iterable

from spacy.language import Language
from spacy.matcher import PhraseMatcher
from spacy.tokens import Doc

from football_kg.models.entity import Entity


_LOAN_MARKER = re.compile(r"^\s*[→➜]\s*")
_CLUB_SUFFIX = re.compile(
    r"\s+(?:A\.?F\.?C\.?|F\.?C\.?|C\.?F\.?|S\.?C\.?|A\.?C\.?)$",
    re.IGNORECASE,
)


def _surface_forms(entity: Entity) -> set[str]:
    """Build conservative aliases commonly used in Wikipedia prose."""
    result: set[str] = set()
    for raw in {entity.name, entity.canonical_title or "", *entity.aliases}:
        value = raw.strip()
        if not value:
            continue
        result.add(value)
        without_loan_marker = _LOAN_MARKER.sub("", value).strip()
        if without_loan_marker:
            result.add(without_loan_marker)
        if str(entity.entity_type) == "Club":
            short_name = _CLUB_SUFFIX.sub("", without_loan_marker).strip()
            if len(short_name) >= 3:
                result.add(short_name)
    return result


@dataclass(frozen=True)
class LinkedSpan:
    entity_id: str
    entity_type: str
    roles: tuple[str, ...]
    name: str
    start: int
    end: int
    verification_status: str = "accepted"


class DictionaryEntityLinker:
    def __init__(self, nlp: Language, entities: Iterable[Entity]) -> None:
        self.nlp = nlp
        self.entities = {entity.entity_id: entity for entity in entities}
        self.matcher = PhraseMatcher(nlp.vocab, attr="LOWER")
        for entity in self.entities.values():
            aliases = _surface_forms(entity)
            patterns = [nlp.make_doc(alias) for alias in aliases if alias.strip()]
            if patterns:
                self.matcher.add(entity.entity_id, patterns)

    def link(self, doc_or_text: Doc | str) -> list[LinkedSpan]:
        doc = self.nlp(doc_or_text) if isinstance(doc_or_text, str) else doc_or_text
        matches = self.matcher(doc)
        candidates: list[LinkedSpan] = []
        for match_id, start, end in matches:
            entity_id = self.nlp.vocab.strings[match_id]
            entity = self.entities[entity_id]
            candidates.append(
                LinkedSpan(
                    entity_id=entity_id,
                    entity_type=str(entity.entity_type),
                    roles=tuple(entity.roles),
                    name=entity.name,
                    start=start,
                    end=end,
                    verification_status=str(entity.verification_status),
                )
            )
        # Resolve duplicate IDs on the exact same surface before applying the
        # longest-span policy. A crawled/accepted entity should replace its old
        # unresolved placeholder; two accepted entities remain truly ambiguous.
        by_span: dict[tuple[int, int], dict[str, LinkedSpan]] = {}
        for item in candidates:
            by_span.setdefault((item.start, item.end), {})[item.entity_id] = item
        resolved: list[LinkedSpan] = []
        for items_by_id in by_span.values():
            items = list(items_by_id.values())
            if len(items) == 1:
                resolved.append(items[0])
                continue
            accepted = [
                item
                for item in items
                if str(self.entities[item.entity_id].verification_status) == "accepted"
            ]
            if len(accepted) == 1:
                resolved.append(accepted[0])

        resolved.sort(key=lambda item: (item.start, -(item.end - item.start), item.entity_id))
        selected: list[LinkedSpan] = []
        occupied: set[int] = set()
        for item in resolved:
            positions = set(range(item.start, item.end))
            if positions & occupied:
                continue
            selected.append(item)
            occupied.update(positions)
        return sorted(selected, key=lambda item: item.start)
