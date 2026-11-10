from datetime import datetime, timezone
from pathlib import Path
import re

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
        self.page_entities: dict[str, Entity] = {}
        self.entities_by_name: dict[str, Entity] = {}
        for entity in entities:
            for value in {entity.name, entity.canonical_title or "", *entity.aliases}:
                if value:
                    self.entities_by_name[value.casefold()] = entity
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
        doc = self.nlp(sentence) if isinstance(sentence, str) else sentence.as_doc() if isinstance(sentence, Span) else sentence
        sentence_text = doc.text
        linked = self.linker.link(doc)
        page_entity = self.page_entities.get((page_title or "").casefold())
        surname = page_entity.name.rsplit(" ", 1)[-1] if page_entity else ""
        refers_to_page_subject = bool(
            re.search(
                r"\b(?:he|she|they|his|her|their|him)\b",
                sentence_text,
                re.IGNORECASE,
            )
            or (
                len(surname) >= 3
                and re.search(rf"\b{re.escape(surname)}\b", sentence_text, re.IGNORECASE)
            )
        )
        page_span = next(
            (
                item
                for item in linked
                if page_entity and item.entity_id == page_entity.entity_id
            ),
            None,
        )
        if (
            page_entity
            and refers_to_page_subject
            and page_span is None
        ):
            page_span = LinkedSpan(
                entity_id=page_entity.entity_id,
                entity_type="Person",
                roles=tuple(page_entity.roles),
                name=page_entity.name,
                start=0,
                end=0,
            )
            linked.insert(0, page_span)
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
            arguments = extract_arguments(match, linked)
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
            )
            reason = semantic.reason
            if arguments is None:
                reason = reason or "unresolved_arguments"
                # Rejected rows still need identifiable endpoints to satisfy the relation schema.
                if len(linked) < 2:
                    continue
                source, target = linked[0], linked[-1]
                context_club = None
                context_person = None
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
            status = (
                VerificationStatus.REJECTED
                if reason
                else VerificationStatus.CANDIDATE
                if needs_review
                else VerificationStatus.ACCEPTED
            )
            relations.append(
                Relation(
                    source_id=source.entity_id,
                    target_id=target.entity_id,
                    relation_type=match.relation,
                    context_club_id=context_club.entity_id if context_club else None,
                    context_person_id=context_person.entity_id if context_person else None,
                    method="dependency_rule" if "passive" in match.rule_id else "spacy_matcher",
                    rule_ids=[match.rule_id],
                    confidence_tier=(
                        ConfidenceTier.NEEDS_REVIEW if needs_review else ConfidenceTier.RULE_HIGH
                    ),
                    verification_status=status,
                    evidence_refs=[evidence.evidence_id],
                    source_urls=[source_url],
                    rejection_reason=reason,
                )
            )
        return relations, [evidence] if relations else []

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
