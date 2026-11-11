from football_kg.extraction.quality_gates import validate_graph
from football_kg.models.entity import Entity
from football_kg.models.evidence import Evidence
from football_kg.models.relation import Relation


def test_integrity_rejects_orphan_endpoint() -> None:
    entity = Entity(entity_id="player", entity_type="Person", name="P", roles=["player"])
    evidence = Evidence(
        source_url="fixture://one",
        sentence="P played for C.",
        retrieved_at="2026-11-02T00:00:00Z",
    )
    edge = Relation(
        source_id="player",
        target_id="missing-club",
        relation_type="PLAYED_FOR",
        method="fixture",
        confidence_tier="structured_high",
        verification_status="accepted",
        evidence_refs=[evidence.evidence_id],
        source_urls=[evidence.source_url],
    )
    report = validate_graph([entity], [edge], [evidence])
    assert not report["valid"]
    assert report["errors"][0]["reason"] == "orphan_endpoint"


def test_integrity_rejects_accepted_edge_with_unresolved_endpoint() -> None:
    player = Entity(entity_id="player", entity_type="Person", name="P", roles=["player"])
    club = Entity(
        entity_id="unresolved:club",
        entity_type="Club",
        name="C",
        roles=["club"],
        verification_status="candidate",
    )
    evidence = Evidence(
        source_url="fixture://unresolved",
        sentence="P played for C.",
        retrieved_at="2026-11-02T00:00:00Z",
    )
    edge = Relation(
        source_id=player.entity_id,
        target_id=club.entity_id,
        relation_type="PLAYED_FOR",
        method="fixture",
        confidence_tier="rule_high",
        verification_status="accepted",
        evidence_refs=[evidence.evidence_id],
        source_urls=[evidence.source_url],
    )

    report = validate_graph([player, club], [edge], [evidence])

    assert not report["valid"]
    assert {row["reason"] for row in report["errors"]} == {"unresolved_endpoint"}
