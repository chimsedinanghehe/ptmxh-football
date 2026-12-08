import pandas as pd
import pytest

from football_kg.evaluation.quality_metrics import (
    entity_linking_metrics,
    ner_metrics,
    relation_extraction_metrics,
    schema_quality_metrics,
)
from football_kg.models.entity import Entity
from football_kg.models.evidence import Evidence
from football_kg.models.relation import Relation


def test_relation_metrics_include_micro_macro_and_per_type() -> None:
    gold = pd.DataFrame(
        [
            {"head": "p1", "relation_type": "PLAYED_FOR", "tail": "c1"},
            {"head": "p2", "relation_type": "PLAYED_FOR", "tail": "c1"},
            {"head": "m1", "relation_type": "MANAGED_CLUB", "tail": "c1"},
        ]
    )
    predicted = pd.DataFrame(
        [
            {"source_id": "p1", "relation_type": "PLAYED_FOR", "target_id": "c1"},
            {"source_id": "p3", "relation_type": "PLAYED_FOR", "target_id": "c1"},
            {"source_id": "m1", "relation_type": "MANAGED_CLUB", "target_id": "c1"},
        ]
    )

    report = relation_extraction_metrics(gold, predicted)

    assert report["tp"] == 2
    assert report["fp"] == 1
    assert report["fn"] == 1
    assert report["micro_precision"] == pytest.approx(2 / 3)
    assert report["micro_recall"] == pytest.approx(2 / 3)
    assert report["micro_f1"] == pytest.approx(2 / 3)
    assert report["per_type"]["PLAYED_FOR"]["f1"] == pytest.approx(0.5)
    assert report["per_type"]["MANAGED_CLUB"]["f1"] == pytest.approx(1.0)


def test_ner_and_entity_linking_metrics() -> None:
    gold = pd.DataFrame(
        [
            {"document_id": "d1", "start": 0, "end": 5, "entity_type": "Person"},
            {"document_id": "d1", "start": 10, "end": 15, "entity_type": "Club"},
        ]
    )
    predicted = pd.DataFrame(
        [
            {"document_id": "d1", "start": 0, "end": 5, "entity_type": "Person"},
            {"document_id": "d1", "start": 10, "end": 15, "entity_type": "Person"},
        ]
    )
    links = pd.DataFrame(
        [
            {"gold_entity_id": "wd:1", "predicted_entity_id": "wd:1"},
            {"gold_entity_id": "wd:2", "predicted_entity_id": "wd:3"},
            {"gold_entity_id": "wd:4", "predicted_entity_id": ""},
        ]
    )

    ner = ner_metrics(gold, predicted)
    linking = entity_linking_metrics(links)

    assert ner["tp"] == 1
    assert ner["fp"] == 1
    assert ner["fn"] == 1
    assert linking["coverage"] == pytest.approx(2 / 3)
    assert linking["accuracy_all_mentions"] == pytest.approx(1 / 3)
    assert linking["accuracy_resolved"] == pytest.approx(0.5)


def test_schema_quality_reports_compliance_and_duplicates() -> None:
    player = Entity(entity_id="p1", entity_type="Person", name="Player", roles=["player"])
    club = Entity(entity_id="c1", entity_type="Club", name="Club", roles=["club"])
    evidence = Evidence(
        source_url="https://example.test/source",
        sentence="Player played for Club.",
        retrieved_at="2026-01-01T00:00:00+00:00",
    )
    edge = Relation(
        source_id="p1",
        target_id="c1",
        relation_type="PLAYED_FOR",
        method="rule",
        confidence_tier="rule_high",
        verification_status="accepted",
        evidence_refs=[str(evidence.evidence_id)],
        source_urls=[evidence.source_url],
    )

    report = schema_quality_metrics([player, club], [edge], [evidence])

    assert report["valid"] is True
    assert report["class_assignment_rate"] == 1.0
    assert report["schema_compliance_rate"] == 1.0
    assert report["evidence_coverage_rate"] == 1.0
