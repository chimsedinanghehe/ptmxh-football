from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Iterable

from football_kg.models.relation import Relation


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _relation_index(relations: Iterable[Relation]) -> dict[str, str]:
    return {
        str(relation.edge_id): str(relation.relation_type)
        for relation in relations
        if relation.edge_id
    }


def start_crawl_batch(
    relations: Iterable[Relation],
    *,
    requested_pages: int,
    pages_before: int,
) -> dict[str, object]:
    """Capture the accepted graph before a crawl batch starts."""
    baseline = _relation_index(relations)
    return {
        "batch_id": _utc_now(),
        "status": "crawling",
        "started_at": _utc_now(),
        "requested_pages": requested_pages,
        "pages_before": pages_before,
        "baseline": {
            "total_relations": len(baseline),
            "relation_types": dict(sorted(Counter(baseline.values()).items())),
            "edges": baseline,
        },
    }


def finish_crawl_batch(
    state: dict[str, object],
    *,
    pages_after: int,
    new_pages: int,
    failed_pages: int,
) -> dict[str, object]:
    """Mark a crawl batch ready for the downstream processing phase."""
    return {
        **state,
        "status": "awaiting_processing",
        "crawl_finished_at": _utc_now(),
        "pages_after": pages_after,
        "new_pages": new_pages,
        "failed_pages": failed_pages,
    }


def calculate_relation_growth(
    state: dict[str, object], relations: Iterable[Relation]
) -> dict[str, object] | None:
    """Compare the processed graph with the pre-crawl edge snapshot."""
    if state.get("status") != "awaiting_processing":
        return None
    baseline_value = state.get("baseline", {})
    if not isinstance(baseline_value, dict):
        return None
    previous_value = baseline_value.get("edges", {})
    if not isinstance(previous_value, dict):
        return None
    previous = {str(edge_id): str(kind) for edge_id, kind in previous_value.items()}
    current = _relation_index(relations)
    added_ids = current.keys() - previous.keys()
    removed_ids = previous.keys() - current.keys()
    added_by_type = Counter(current[edge_id] for edge_id in added_ids)
    removed_by_type = Counter(previous[edge_id] for edge_id in removed_ids)
    return {
        "batch_id": state.get("batch_id"),
        "completed_at": _utc_now(),
        "requested_pages": state.get("requested_pages", 0),
        "new_pages": state.get("new_pages", 0),
        "failed_pages": state.get("failed_pages", 0),
        "previous_relations": len(previous),
        "current_relations": len(current),
        "new_relations": len(added_ids),
        "removed_relations": len(removed_ids),
        "net_change": len(current) - len(previous),
        "new_by_type": dict(sorted(added_by_type.items())),
        "removed_by_type": dict(sorted(removed_by_type.items())),
    }

