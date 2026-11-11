from collections import Counter

from football_kg.models.entity import Entity
from football_kg.models.enums import RELATION_ENDPOINT_TYPES, RelationType
from football_kg.models.evidence import Evidence
from football_kg.models.relation import Relation


def validate_graph(
    entities: list[Entity], relations: list[Relation], evidence: list[Evidence]
) -> dict[str, object]:
    entity_map = {entity.entity_id: entity for entity in entities}
    evidence_ids = {item.evidence_id for item in evidence}
    errors: list[dict[str, str]] = []
    duplicate_ids = [item for item, count in Counter(r.edge_id for r in relations).items() if count > 1]
    for edge_id in duplicate_ids:
        errors.append({"edge_id": edge_id, "reason": "duplicate_edge"})
    for relation in relations:
        if relation.source_id not in entity_map or relation.target_id not in entity_map:
            errors.append({"edge_id": relation.edge_id, "reason": "orphan_endpoint"})
            continue
        if relation.source_id == relation.target_id:
            errors.append({"edge_id": relation.edge_id, "reason": "self_loop"})
        if str(relation.verification_status) == "rejected":
            continue
        missing = set(relation.evidence_refs) - evidence_ids
        if missing:
            errors.append({"edge_id": relation.edge_id, "reason": "missing_evidence"})
        relation_type = RelationType(str(relation.relation_type))
        source_allowed, target_allowed = RELATION_ENDPOINT_TYPES[relation_type]
        source = entity_map[relation.source_id]
        target = entity_map[relation.target_id]
        if any(
            str(entity.verification_status) != "accepted"
            for entity in (source, target)
        ):
            errors.append({"edge_id": relation.edge_id, "reason": "unresolved_endpoint"})
        source_tags = set(source.roles) | ({"club"} if str(source.entity_type) == "Club" else set())
        target_tags = set(target.roles) | ({"club"} if str(target.entity_type) == "Club" else set())
        if not source_tags.intersection(source_allowed) or not target_tags.intersection(target_allowed):
            errors.append({"edge_id": relation.edge_id, "reason": "entity_type_mismatch"})
    return {
        "valid": not errors,
        "entities": len(entities),
        "relations": len(relations),
        "evidence": len(evidence),
        "errors": errors,
    }


def accepted_relations(relations: list[Relation]) -> list[Relation]:
    return [
        relation
        for relation in relations
        if str(relation.verification_status) in {"accepted", "reviewed"}
    ]
