from dataclasses import dataclass
from pathlib import Path

from spacy.language import Language
from spacy.matcher import DependencyMatcher, Matcher, PhraseMatcher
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
    matcher_mode: str = "phrase_matcher"
    pattern: dict[str, object] | None = None


class ConfiguredRuleMatcher:
    def __init__(self, nlp: Language, rules_dir: str | Path) -> None:
        self.nlp = nlp
        self.phrase_matcher = PhraseMatcher(nlp.vocab, attr="LOWER")
        self.token_matcher = Matcher(nlp.vocab)
        self.dependency_matcher = DependencyMatcher(nlp.vocab)
        self.has_lemma = "lemmatizer" in nlp.pipe_names
        self.has_parser = "parser" in nlp.pipe_names
        self.metadata: dict[str, dict[str, object]] = {}
        for path in sorted(Path(rules_dir).glob("*.yaml")):
            rule_file = load_yaml(path)
            relation = rule_file.get("relation")
            if not relation:
                continue
            for pattern in rule_file.get("patterns", []):
                rule_id = pattern["id"]
                mode = str(pattern.get("mode", "token_matcher"))
                trigger_lemmas = {
                    str(value).casefold() for value in pattern.get("trigger_lemmas", [])
                }
                for index, phrase in enumerate(pattern.get("phrases", [])):
                    label = f"{relation}::{rule_id}::{index}"
                    self.metadata[label] = {
                        "relation": relation,
                        "rule_id": rule_id,
                        "phrase": phrase,
                        "validation": rule_file.get("validation", {}),
                        "review": rule_file.get("review", "optional"),
                        "matcher_mode": "phrase_matcher",
                        "pattern": pattern,
                    }

                    # PhraseMatcher remains the deterministic fallback when the spaCy
                    # model is unavailable. With a lemmatizer, token rules also match
                    # inflections such as "are influenced by" for "was influenced by".
                    if mode == "dependency_matcher" and self.has_parser:
                        # The dependency anchor registered below is authoritative.
                        # Exact phrases are retained only as a tokenizer-only fallback.
                        continue
                    if self.has_lemma and trigger_lemmas:
                        phrase_doc = nlp(str(phrase))
                        token_pattern: list[dict[str, object]] = []
                        for token in phrase_doc:
                            lemma = token.lemma_.casefold()
                            if lemma in trigger_lemmas or token.pos_ == "AUX":
                                token_pattern.append({"LEMMA": lemma})
                            else:
                                token_pattern.append({"LOWER": token.lower_})
                        token_label = f"TOKEN::{label}"
                        self.token_matcher.add(token_label, [token_pattern])
                        self.metadata[token_label] = {
                            **self.metadata[label],
                            "matcher_mode": "token_matcher",
                        }
                    else:
                        self.phrase_matcher.add(label, [nlp.make_doc(phrase)])

                # Dependency-mode rules are not aliases for phrase matching. When a
                # parser is installed, the configured trigger becomes a dependency
                # anchor and context/argument gates decide whether the clause is valid.
                if mode == "dependency_matcher" and self.has_parser and trigger_lemmas:
                    dep_label = f"DEP::{relation}::{rule_id}"
                    self.dependency_matcher.add(
                        dep_label,
                        [
                            [
                                {
                                    "RIGHT_ID": "trigger",
                                    "RIGHT_ATTRS": {"LEMMA": {"IN": sorted(trigger_lemmas)}},
                                }
                            ]
                        ],
                    )
                    self.metadata[dep_label] = {
                        "relation": relation,
                        "rule_id": rule_id,
                        "phrase": "/".join(sorted(trigger_lemmas)),
                        "validation": rule_file.get("validation", {}),
                        "review": rule_file.get("review", "optional"),
                        "matcher_mode": "dependency_matcher",
                        "pattern": pattern,
                    }

    def match(self, doc: Doc) -> list[RuleMatch]:
        matches: list[RuleMatch] = []
        seen: set[tuple[str, str, int, int]] = set()
        matched_rules: set[tuple[str, str]] = set()
        linear_matches = [*self.phrase_matcher(doc), *self.token_matcher(doc)]
        linear_matches.sort(key=lambda item: (item[1], -(item[2] - item[1])))
        occupied_by_rule: dict[tuple[str, str], set[int]] = {}
        for match_id, start, end in linear_matches:
            label = self.nlp.vocab.strings[match_id]
            data = self.metadata[label]
            key = (str(data["relation"]), str(data["rule_id"]), start, end)
            if key in seen:
                continue
            rule_key = (key[0], key[1])
            positions = set(range(start, end))
            if positions & occupied_by_rule.setdefault(rule_key, set()):
                continue
            occupied_by_rule[rule_key].update(positions)
            seen.add(key)
            matched_rules.add(rule_key)
            matches.append(RuleMatch(start=start, end=end, **data))

        for match_id, token_ids in self.dependency_matcher(doc):
            label = self.nlp.vocab.strings[match_id]
            data = self.metadata[label]
            rule_key = (str(data["relation"]), str(data["rule_id"]))
            # Prefer the more specific linear match when it already fired.
            if rule_key in matched_rules:
                continue
            start = min(token_ids)
            end = max(token_ids) + 1
            if not self._dependency_context_allowed(doc, data):
                continue
            key = (*rule_key, start, end)
            if key in seen:
                continue
            seen.add(key)
            matches.append(RuleMatch(start=start, end=end, **data))
        return matches

    @staticmethod
    def _dependency_context_allowed(doc: Doc, data: dict[str, object]) -> bool:
        """Keep dependency anchors precise enough to be useful as candidates."""
        lowered = doc.text.casefold()
        relation = str(data["relation"])
        if relation == "ASSISTANT_TO":
            # Inflected passive forms are already covered by the lemma token rule.
            return False
        if relation == "TACTICALLY_INFLUENCED_BY":
            if str(data["rule_id"]) == "cited_coaching_influence_v1":
                return "influence" in lowered and " as " in lowered and any(
                    cue in lowered
                    for cue in (
                        "tactic",
                        "style",
                        "philosophy",
                        "coaching",
                        "coach",
                        "manager",
                        "training",
                    )
                )
            return any(
                cue in lowered
                for cue in (
                    "tactic",
                    "style",
                    "philosophy",
                    "coaching",
                    "manager",
                    "playing under",
                    "inspiration",
                    "training method",
                )
            ) and any(cue in lowered for cue in (" by ", " from ", " under "))
        if relation == "BROKERED_TRANSFER":
            return any(cue in lowered for cue in ("transfer", "move", "deal")) and any(
                cue in lowered for cue in ("agent", "representative", "intermediary")
            )
        if relation == "CONFLICTED_WITH":
            if str(data["rule_id"]) == "violent_incident_v1":
                return any(
                    cue in lowered
                    for cue in (
                        "club",
                        "team",
                        "coach",
                        "manager",
                        "player",
                        "football",
                        "teammate",
                        "midfielder",
                        "defender",
                        "goalkeeper",
                        "match",
                        "tournament",
                    )
                )
            return " with " in lowered and any(
                cue in lowered
                for cue in (
                    "club",
                    "team",
                    "coach",
                    "manager",
                    "player",
                    "football",
                    "teammate",
                    "midfielder",
                    "defender",
                    "goalkeeper",
                    "referee",
                    "match",
                    "training",
                    "international",
                    "tournament",
                    "touchline",
                )
            )
        if relation == "TRANSFERRED_TO":
            return True
        return False
