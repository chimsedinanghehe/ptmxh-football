from football_kg.extraction.deduplicator import deduplicate_relations
from football_kg.models.relation import Relation


def relation(evidence: str, source_url: str) -> Relation:
    return Relation(
        source_id="player",
        target_id="club",
        relation_type="PLAYED_FOR",
        event_key="2020",
        method="fixture",
        confidence_tier="structured_high",
        verification_status="accepted",
        evidence_refs=[evidence],
        source_urls=[source_url],
    )


def test_same_edge_from_two_sources_merges_evidence() -> None:
    rows = deduplicate_relations([relation("ev:1", "fixture://1"), relation("ev:2", "fixture://2")])
    assert len(rows) == 1
    assert rows[0].evidence_refs == ["ev:1", "ev:2"]


def test_rerun_is_idempotent() -> None:
    row = relation("ev:1", "fixture://1")
    assert len(deduplicate_relations([row, row])) == 1

