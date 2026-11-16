from football_kg.extraction.export_graph import (
    EVIDENCE_REVIEW_COLUMNS,
    build_evidence_review_rows,
    export_evidence_review,
)
from football_kg.models.entity import Entity
from football_kg.models.evidence import Evidence
from football_kg.models.relation import Relation
from football_kg.storage.parquet_store import read_table


def test_evidence_review_joins_relation_names_and_sentence(tmp_path) -> None:
    source = Entity(entity_id="person:a", entity_type="Person", name="Coach A", roles=["coach"])
    target = Entity(entity_id="person:b", entity_type="Person", name="Coach B", roles=["coach"])
    evidence = Evidence(
        source_url="https://example.test/a",
        sentence="Coach A was tactically influenced by Coach B.",
        section="Coaching style",
        retrieved_at="2026-01-01T00:00:00+00:00",
    )
    relation = Relation(
        source_id=source.entity_id,
        target_id=target.entity_id,
        relation_type="TACTICALLY_INFLUENCED_BY",
        method="rule_based_text",
        rule_ids=["tactically_influenced_v2"],
        confidence_tier="rule_high",
        verification_status="accepted",
        evidence_refs=[evidence.evidence_id],
        source_urls=[evidence.source_url],
    )

    rows = build_evidence_review_rows([source, target], [relation], [evidence])

    assert rows[0]["source_name"] == "Coach A"
    assert rows[0]["target_name"] == "Coach B"
    assert rows[0]["matched_rules"] == "tactically_influenced_v2"
    assert rows[0]["sentence"] == evidence.sentence
    assert rows[0]["evidence_missing"] is False

    written = export_evidence_review([source, target], [relation], [evidence], tmp_path)
    assert {path.name for path in written} == {
        "evidence_review.csv",
        "evidence_review.parquet",
        "evidence_conflicted_with.csv",
        "evidence_conflicted_with.parquet",
        "evidence_tactically_influenced_by.csv",
        "evidence_tactically_influenced_by.parquet",
    }
    assert list(read_table(tmp_path / "evidence_review.csv")[0]) == list(
        EVIDENCE_REVIEW_COLUMNS
    )


def test_evidence_review_exposes_missing_evidence_reference() -> None:
    source = Entity(entity_id="person:a", entity_type="Person", name="A", roles=["player"])
    target = Entity(entity_id="person:b", entity_type="Person", name="B", roles=["coach"])
    relation = Relation(
        source_id=source.entity_id,
        target_id=target.entity_id,
        relation_type="CONFLICTED_WITH",
        method="rule_based_text",
        rule_ids=["clashed_with_v1"],
        confidence_tier="needs_review",
        verification_status="rejected",
        evidence_refs=["ev:missing"],
        source_urls=[],
        rejection_reason="unresolved_evidence",
    )

    row = build_evidence_review_rows([source, target], [relation], [])[0]

    assert row["evidence_missing"] is True
    assert row["sentence"] == ""
    assert row["rejection_reason"] == "unresolved_evidence"
