from football_kg.models.relation import Relation


_STATUS_PRIORITY = {"rejected": 0, "candidate": 1, "accepted": 2, "reviewed": 3}
_CONFIDENCE_PRIORITY = {
    "needs_review": 0,
    "rule_high": 1,
    "structured_high": 2,
    "reviewed": 3,
}


def deduplicate_relations(relations: list[Relation]) -> list[Relation]:
    grouped: dict[str, list[Relation]] = {}
    for relation in relations:
        grouped.setdefault(relation.edge_id, []).append(relation)
    merged: list[Relation] = []
    for edge_id, rows in sorted(grouped.items()):
        winner = max(rows, key=lambda row: _STATUS_PRIORITY[str(row.verification_status)])
        data = winner.model_dump(mode="json")
        data["edge_id"] = edge_id
        for field in ("evidence_refs", "source_urls", "rule_ids", "seasons", "derived_from"):
            data[field] = sorted({value for row in rows for value in getattr(row, field)})
        data["confidence_tier"] = max(
            (str(row.confidence_tier) for row in rows), key=lambda value: _CONFIDENCE_PRIORITY[value]
        )
        if data["verification_status"] != "rejected":
            data["rejection_reason"] = None
        merged.append(Relation.model_validate(data))
    return merged

