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


def test_representation_from_anchor_and_text_merges() -> None:
    common = {
        "source_id": "player",
        "target_id": "agent",
        "relation_type": "REPRESENTED_BY",
        "confidence_tier": "rule_high",
        "verification_status": "accepted",
    }
    anchor = Relation(
        **common,
        method="wikipedia_anchor",
        rule_ids=["explicit_agent_link_v1"],
        evidence_refs=["ev:anchor"],
        source_urls=["https://en.wikipedia.org/wiki/Player"],
    )
    text = Relation(
        **common,
        method="spacy_matcher",
        rule_ids=["represented_by_agent_v1"],
        evidence_refs=["ev:text"],
        source_urls=["https://en.wikipedia.org/wiki/Player"],
    )

    rows = deduplicate_relations([anchor, text])

    assert len(rows) == 1
    assert rows[0].evidence_refs == ["ev:anchor", "ev:text"]


def test_symmetric_conflict_deduplicates_reverse_directions() -> None:
    common = {
        "relation_type": "CONFLICTED_WITH",
        "method": "spacy_matcher",
        "confidence_tier": "rule_high",
        "verification_status": "accepted",
        "source_urls": ["fixture://conflict"],
    }
    forward = Relation(
        **common,
        source_id="person:a",
        target_id="person:b",
        evidence_refs=["ev:forward"],
    )
    reverse = Relation(
        **common,
        source_id="person:b",
        target_id="person:a",
        evidence_refs=["ev:reverse"],
    )

    rows = deduplicate_relations([forward, reverse])

    assert len(rows) == 1
    assert rows[0].evidence_refs == ["ev:forward", "ev:reverse"]
