from datetime import datetime, timezone
from pathlib import Path
import re
import unicodedata

from spacy.tokens import Doc, Span

from football_kg.config import load_yaml
from football_kg.models.entity import Entity
from football_kg.models.enums import ConfidenceTier, VerificationStatus
from football_kg.models.evidence import Evidence
from football_kg.models.relation import Relation
from football_kg.nlp.argument_extractor import Arguments, extract_arguments
from football_kg.nlp.context_validator import validate_context
from football_kg.nlp.entity_linker import DictionaryEntityLinker
from football_kg.nlp.entity_linker import LinkedSpan
from football_kg.nlp.matcher_rules import ConfiguredRuleMatcher
from football_kg.nlp.negation_filter import SemanticFilter
from football_kg.nlp.pipeline import load_nlp


# What a player or team "managed" when the verb means achieved: "managed six league goals".
_ACHIEVEMENTS = {
    "goal", "appearance", "cap", "assist", "trick", "double", "brace", "start",
    "finish", "win", "victory", "draw", "point", "sheet",
}


class TextRelationExtractor:
    def __init__(
        self,
        entities: list[Entity],
        rules_dir: str | Path = "config/rules",
        stop_patterns: str | Path = "config/stop_patterns.yaml",
        model_name: str = "en_core_web_sm",
    ) -> None:
        self.nlp = load_nlp(model_name)
        self.linker = DictionaryEntityLinker(self.nlp, entities)
        self.entities = {entity.entity_id: entity for entity in entities}
        self.page_entities: dict[str, Entity] = {}
        self.page_clubs: dict[str, Entity] = {}
        self.entities_by_name: dict[str, Entity] = {}
        for entity in entities:
            for value in {entity.name, entity.canonical_title or "", *entity.aliases}:
                if value:
                    self.entities_by_name[value.casefold()] = entity
            if str(entity.entity_type) == "Club":
                for value in {entity.name, entity.canonical_title or "", *entity.aliases}:
                    if value:
                        self.page_clubs[value.casefold()] = entity
            if str(entity.entity_type) != "Person":
                continue
            for value in {entity.name, entity.canonical_title or "", *entity.aliases}:
                if value:
                    self.page_entities[value.casefold()] = entity
        self.matcher = ConfiguredRuleMatcher(self.nlp, rules_dir)
        stop = load_yaml(stop_patterns)
        self.semantic_filter = SemanticFilter(
            stop.get("negation", []), stop.get("hypothetical", []), stop.get("rumour", [])
        )

    def extract(
        self,
        sentence: str | Doc | Span,
        source_url: str,
        page_id: str | None = None,
        revision_id: str | None = None,
        section: str | None = None,
        source_type: str = "fixture",
        page_title: str | None = None,
        career: dict[str, list[dict[str, object]]] | None = None,
    ) -> tuple[list[Relation], list[Evidence]]:
        doc = (
            self.nlp(sentence)
            if isinstance(sentence, str)
            else sentence.as_doc()
            if isinstance(sentence, Span)
            else sentence
        )
        sentence_text = doc.text
        linked = self.linker.link(doc)
        page_entity = self.page_entities.get((page_title or "").casefold())
        page_club_entity = self.page_clubs.get((page_title or "").casefold())
        surname = page_entity.name.rsplit(" ", 1)[-1] if page_entity else ""
        folded_sentence = self._fold_text(sentence_text)
        folded_surname = self._fold_text(surname)
        family_subject = bool(
            page_entity
            and re.match(
                rf"^\s*(?:(?:his|her|their)|{re.escape(folded_surname)}(?:'|\u2019)s)\s+"
                r"(?:son|daughter|brother|sister|father|mother|grandson|granddaughter|"
                r"nephew|niece)\b",
                folded_sentence,
                re.IGNORECASE,
            )
        )
        refers_to_page_subject = bool(
            not family_subject
            and (
                re.search(
                    r"\b(?:he|she|they|his|her|their|him|himself|herself|themselves)\b",
                    sentence_text,
                    re.IGNORECASE,
                )
                or (
                    len(surname) >= 3
                    and re.search(
                        rf"\b{re.escape(folded_surname)}\b",
                        folded_sentence,
                        re.IGNORECASE,
                    )
                )
            )
        )
        page_span = next(
            (item for item in linked if page_entity and item.entity_id == page_entity.entity_id),
            None,
        )
        if page_entity and refers_to_page_subject and page_span is None:
            page_span = LinkedSpan(
                entity_id=page_entity.entity_id,
                entity_type="Person",
                roles=tuple(page_entity.roles),
                name=page_entity.name,
                start=0,
                end=0,
            )
            linked.insert(0, page_span)
        transfer_linked = self._transfer_page_mentions(doc, linked, page_entity, family_subject)
        page_club_span = (
            LinkedSpan(
                entity_id=page_club_entity.entity_id,
                entity_type="Club",
                roles=tuple(page_club_entity.roles),
                name=page_club_entity.name,
                start=0,
                end=0,
            )
            if page_club_entity
            else None
        )
        evidence = Evidence(
            source_url=source_url,
            page_id=page_id,
            revision_id=revision_id,
            section=section,
            sentence=sentence_text,
            char_start=0,
            char_end=len(sentence_text),
            retrieved_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            source_type=source_type,
            source_license="test fixture" if source_type == "fixture" else None,
        )
        relations: list[Relation] = []
        for match in self.matcher.match(doc):
            if (
                match.relation == "MANAGED_CLUB"
                and match.rule_id == "managed_club_v1"
                and (
                    re.search(r"\bmanaged\s+(?:to|at\s+least|\d+)", sentence_text, re.IGNORECASE)
                    or self._manages_an_achievement(doc, match.start, match.end, linked)
                )
            ):
                continue
            if (
                match.relation == "REPRESENTED_BY"
                and "agent_subject" in match.rule_id
                and not any("agent" in item.roles for item in linked)
            ):
                continue
            argument_entities = transfer_linked if match.relation == "TRANSFERRED_TO" else linked
            arguments = extract_arguments(match, argument_entities, page_span, page_club_span, doc)
            if (
                arguments is not None
                and page_span is not None
                and refers_to_page_subject
                and match.relation
                in {
                    "ASSISTANT_TO",
                    "TACTICALLY_INFLUENCED_BY",
                    "REPRESENTED_BY",
                    "CONFLICTED_WITH",
                    "LEFT_CLUB_DUE_TO_CONFLICT",
                }
                and "as_possessive" not in match.rule_id
                and "becoming_possessive" not in match.rule_id
                and not (
                    match.relation == "CONFLICTED_WITH"
                    and (
                        "between" in match.rule_id
                        or match.rule_id in {"coordinated_fell_out_v2", "coordinated_dispute_v2"}
                    )
                )
                and arguments.target.entity_id != page_span.entity_id
            ):
                arguments = Arguments(
                    source=page_span,
                    target=arguments.target,
                    context_club=arguments.context_club,
                    context_person=arguments.context_person,
                )
            if arguments is not None and match.relation == "LEFT_CLUB_DUE_TO_CONFLICT":
                previous_club = self._career_club(career or {}, sentence_text)
                if previous_club and previous_club.entity_id != arguments.target.entity_id:
                    destination = arguments.target
                    arguments = Arguments(
                        source=arguments.source,
                        target=LinkedSpan(
                            entity_id=previous_club.entity_id,
                            entity_type="Club",
                            roles=tuple(previous_club.roles),
                            name=previous_club.name,
                            start=0,
                            end=0,
                        ),
                        context_club=destination,
                        context_person=arguments.context_person,
                    )
            validation = match.validation
            semantic = self.semantic_filter.evaluate(
                doc,
                reject_hypothetical=bool(validation.get("reject_hypothetical", True)),
                reject_rumour=bool(validation.get("reject_rumour", False)),
                anchor_start=match.start,
                anchor_end=match.end,
            )
            reason = semantic.reason
            if arguments is None:
                # A relation row requires truthful endpoints. Using the first and last
                # linked names as placeholders created misleading rejected edges; keep
                # unresolved rule hits out of graph candidates instead.
                continue
            else:
                source, target, context_club, context_person = (
                    arguments.source,
                    arguments.target,
                    arguments.context_club,
                    arguments.context_person,
                )
                reason = reason or validate_context(match, arguments, sentence_text)
            if source.entity_id == target.entity_id:
                continue
            needs_review = match.review == "required"
            require_resolved = bool(validation.get("require_resolved_entities", False))
            endpoint_pairs = [(source, target)]
            if (
                arguments is not None
                and reason is None
                and match.relation
                in {
                    "TACTICALLY_INFLUENCED_BY",
                    "CONFLICTED_WITH",
                }
            ):
                if match.rule_id == "page_source_targets_after_list_v1":
                    endpoint_pairs = [
                        (page_span, item)
                        for item in linked
                        if page_span
                        and item.entity_type == "Person"
                        and "coach" in item.roles
                        and item.start >= match.end
                        and item.entity_id != page_span.entity_id
                    ]
                elif match.rule_id == "sources_after_page_target_v1":
                    endpoint_pairs = [
                        (item, page_span)
                        for item in linked
                        if page_span
                        and item.entity_type == "Person"
                        and "coach" in item.roles
                        and item.start >= match.end
                        and item.entity_id != page_span.entity_id
                    ]
                elif match.rule_id == "sources_before_page_target_v1":
                    endpoint_pairs = [
                        (item, page_span)
                        for item in linked
                        if page_span
                        and item.entity_type == "Person"
                        and "coach" in item.roles
                        and item.end <= match.start
                        and item.entity_id != page_span.entity_id
                    ]
                else:
                    endpoint_pairs.extend(
                        (source, item) for item in self._coordinated_targets(doc, target, linked)
                    )
            if (
                arguments is not None
                and reason is None
                and match.relation == "REPRESENTED_BY"
                and "agent_clients" in match.rule_id
            ):
                endpoint_pairs.extend(
                    (item, target) for item in self._coordinated_targets(doc, source, linked)
                )
            for output_source, output_target in endpoint_pairs:
                if output_source.entity_id == output_target.entity_id:
                    continue
                unresolved_endpoint = require_resolved and any(
                    self.entities.get(item.entity_id) is None
                    or str(self.entities[item.entity_id].verification_status) != "accepted"
                    for item in (output_source, output_target)
                )
                status = (
                    VerificationStatus.REJECTED
                    if reason
                    else VerificationStatus.CANDIDATE
                    if needs_review or unresolved_endpoint
                    else VerificationStatus.ACCEPTED
                )
                relations.append(
                    Relation(
                        source_id=output_source.entity_id,
                        target_id=output_target.entity_id,
                        relation_type=match.relation,
                        context_club_id=context_club.entity_id if context_club else None,
                        context_person_id=context_person.entity_id if context_person else None,
                        method=(
                            "dependency_rule"
                            if match.matcher_mode == "dependency_matcher"
                            else "spacy_matcher"
                        ),
                        rule_ids=[match.rule_id],
                        confidence_tier=(
                            ConfidenceTier.NEEDS_REVIEW
                            if needs_review or unresolved_endpoint
                            else ConfidenceTier.RULE_HIGH
                        ),
                        verification_status=status,
                        evidence_refs=[evidence.evidence_id],
                        source_urls=[source_url],
                        rejection_reason=reason,
                    )
                )
        return relations, [evidence] if relations else []

    @staticmethod
    def _manages_an_achievement(doc: Doc, start: int, end: int, linked: list[LinkedSpan]) -> bool:
        """"The Norwegian only managed six league goals ...": "managed" means achieved, not coached.

        The object may hide behind "of" ("a total of 20 appearances", "a career-best of 9 goals").
        A word inside a linked name is not an achievement: "managed Melbourne Victory"."""
        named = {index for item in linked for index in range(item.start, item.end)}
        for verb in doc[start:end]:
            if verb.lemma_ != "manage":
                continue
            for obj in (child for child in verb.children if child.dep_ == "dobj"):
                nouns = [obj, *(grand for child in obj.children if child.lower_ == "of" for grand in child.children)]
                if any(noun.lemma_.casefold() in _ACHIEVEMENTS and noun.i not in named for noun in nouns):
                    return True
        return False

    @staticmethod
    def _fold_text(value: str) -> str:
        """Compare biography surnames even when Wikipedia prose drops accents."""
        return "".join(
            character
            for character in unicodedata.normalize("NFKD", value).casefold()
            if not unicodedata.combining(character)
        )

    @staticmethod
    def _transfer_page_mentions(
        doc: Doc,
        linked: list[LinkedSpan],
        page_entity: Entity | None,
        family_subject: bool,
    ) -> list[LinkedSpan]:
        """Link a biography subject only where its surname or safe pronoun occurs."""
        if page_entity is None or family_subject or "player" not in page_entity.roles:
            return linked
        surname = page_entity.name.rsplit(" ", 1)[-1].casefold()
        result = linked.copy()
        occupied = {i for item in linked if item.start < item.end for i in range(item.start, item.end)}
        for token in doc:
            if token.i in occupied:
                continue
            is_surname = len(surname) >= 3 and token.text.casefold() == surname
            is_pronoun = token.lower_ in {"he", "she", "they"} and token.dep_ in {
                "nsubj", "nsubjpass"
            }
            if is_pronoun and any(
                item.entity_type == "Person"
                and item.entity_id != page_entity.entity_id
                and item.start < token.i
                for item in linked
            ):
                is_pronoun = False
            if not (is_surname or is_pronoun):
                continue
            result.append(
                LinkedSpan(
                    entity_id=page_entity.entity_id,
                    entity_type="Person",
                    roles=tuple(page_entity.roles),
                    name=page_entity.name,
                    start=token.i,
                    end=token.i + 1,
                )
            )
        return sorted(result, key=lambda item: item.start)

    @staticmethod
    def _coordinated_targets(
        doc: Doc, primary: LinkedSpan, linked: list[LinkedSpan]
    ) -> list[LinkedSpan]:
        if primary.end <= primary.start:
            return []
        root = doc[primary.end - 1]
        result: list[LinkedSpan] = []
        for candidate in linked:
            if (
                candidate.entity_id == primary.entity_id
                or candidate.entity_type != primary.entity_type
                or candidate.end <= candidate.start
            ):
                continue
            token = doc[candidate.end - 1]
            while token.dep_ == "conj" and token.head != token:
                if token.head.i == root.i:
                    result.append(candidate)
                    break
                token = token.head
        return result

    def _career_club(
        self, career: dict[str, list[dict[str, object]]], sentence: str
    ) -> Entity | None:
        year_match = re.search(r"\b(?:19|20)\d{2}\b", sentence)
        if year_match is None:
            return None
        year = int(year_match.group())
        candidates: list[tuple[int, Entity]] = []
        for section in ("senior_career", "managerial_career"):
            for row in career.get(section, []):
                start = row.get("start_year")
                end = row.get("end_year")
                if not isinstance(start, int) or year < start:
                    continue
                if isinstance(end, int) and year > end:
                    continue
                name = str(row.get("club_title") or row.get("club") or "").casefold()
                club = self.entities_by_name.get(name)
                if club and str(club.entity_type) == "Club":
                    candidates.append((start, club))
        return max(candidates, key=lambda item: item[0])[1] if candidates else None
