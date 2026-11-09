from datetime import datetime, timezone
from pathlib import Path

from football_kg.config import load_yaml
from football_kg.models.entity import Entity
from football_kg.models.enums import ConfidenceTier, VerificationStatus
from football_kg.models.evidence import Evidence
from football_kg.models.relation import Relation
from football_kg.nlp.argument_extractor import extract_arguments
from football_kg.nlp.context_validator import validate_context
from football_kg.nlp.entity_linker import DictionaryEntityLinker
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
        self.matcher = ConfiguredRuleMatcher(self.nlp, rules_dir)
        stop = load_yaml(stop_patterns)
        self.semantic_filter = SemanticFilter(
            stop.get("negation", []), stop.get("hypothetical", []), stop.get("rumour", [])
        )

    def extract(
        self,
        sentence: str,
        source_url: str,
        page_id: str | None = None,
        revision_id: str | None = None,
        section: str | None = None,
        source_type: str = "fixture",
    ) -> tuple[list[Relation], list[Evidence]]:
        doc = self.nlp(sentence)
        linked = self.linker.link(doc)
        evidence = Evidence(
            source_url=source_url,
            page_id=page_id,
            revision_id=revision_id,
            section=section,
            sentence=sentence,
            char_start=0,
            char_end=len(sentence),
            retrieved_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            source_type=source_type,
            source_license="test fixture" if source_type == "fixture" else None,
        )
        relations: list[Relation] = []
        for match in self.matcher.match(doc):
            arguments = extract_arguments(match, linked)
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
            else:
                source, target, context_club = (
                    arguments.source,
                    arguments.target,
                    arguments.context_club,
                )
                reason = reason or validate_context(match, arguments, sentence)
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
