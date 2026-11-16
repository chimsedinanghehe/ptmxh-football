from football_kg.analysis.batch_growth import (
    calculate_relation_growth,
    finish_crawl_batch,
    start_crawl_batch,
)
from football_kg.models.relation import Relation


def relation(edge_id: str, relation_type: str = "PLAYED_FOR") -> Relation:
    return Relation(
        edge_id=edge_id,
        source_id=f"person:{edge_id}",
        target_id="club:one",
        relation_type=relation_type,
        method="test",
        confidence_tier="structured_high",
        verification_status="accepted",
        evidence_refs=[f"evidence:{edge_id}"],
        source_urls=["https://en.wikipedia.org/wiki/Test"],
    )


def test_relation_growth_uses_stable_edge_ids() -> None:
    state = start_crawl_batch(
        [relation("kept"), relation("removed")],
        requested_pages=1000,
        pages_before=100,
    )
    state = finish_crawl_batch(
        state,
        pages_after=1100,
        new_pages=1000,
        failed_pages=0,
    )

    growth = calculate_relation_growth(
        state,
        [relation("kept"), relation("new", "MANAGED_CLUB")],
    )

    assert growth is not None
    assert growth["new_relations"] == 1
    assert growth["removed_relations"] == 1
    assert growth["net_change"] == 0
    assert growth["new_by_type"] == {"MANAGED_CLUB": 1}
    assert growth["removed_by_type"] == {"PLAYED_FOR": 1}


def test_relation_growth_waits_for_finished_crawl() -> None:
    state = start_crawl_batch([], requested_pages=10, pages_before=0)

    assert calculate_relation_growth(state, []) is None
