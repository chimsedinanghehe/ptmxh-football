from dataclasses import dataclass
from pathlib import Path

from spacy.language import Language
from spacy.matcher import PhraseMatcher
from spacy.tokens import Doc

from football_kg.config import load_yaml


@dataclass(frozen=True)
class RuleMatch:
    relation: str
    rule_id: str
    phrase: str
    start: int
    end: int
    validation: dict[str, object]
    review: str


class ConfiguredRuleMatcher:
    def __init__(self, nlp: Language, rules_dir: str | Path) -> None:
        self.nlp = nlp
        self.matcher = PhraseMatcher(nlp.vocab, attr="LOWER")
        self.metadata: dict[str, dict[str, object]] = {}
        for path in sorted(Path(rules_dir).glob("*.yaml")):
            rule_file = load_yaml(path)
            relation = rule_file.get("relation")
            if not relation:
                continue
            for pattern in rule_file.get("patterns", []):
                rule_id = pattern["id"]
                for index, phrase in enumerate(pattern.get("phrases", [])):
                    label = f"{relation}::{rule_id}::{index}"
                    self.matcher.add(label, [nlp.make_doc(phrase)])
                    self.metadata[label] = {
                        "relation": relation,
                        "rule_id": rule_id,
                        "phrase": phrase,
                        "validation": rule_file.get("validation", {}),
                        "review": rule_file.get("review", "optional"),
                    }

    def match(self, doc: Doc) -> list[RuleMatch]:
        matches: list[RuleMatch] = []
        for match_id, start, end in self.matcher(doc):
            label = self.nlp.vocab.strings[match_id]
            data = self.metadata[label]
            matches.append(RuleMatch(start=start, end=end, **data))
        return matches

