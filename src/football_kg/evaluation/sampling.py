import random
from collections import defaultdict

from football_kg.models.relation import Relation


def stratified_sample(
    relations: list[Relation], target: int = 200, seed: int = 42
) -> list[Relation]:
    grouped: dict[str, list[Relation]] = defaultdict(list)
    for relation in relations:
        grouped[str(relation.relation_type)].append(relation)
    if not grouped:
        return []
    generator = random.Random(seed)
    per_type = max(1, target // len(grouped))
    sampled: list[Relation] = []
    leftovers: list[Relation] = []
    for relation_type in sorted(grouped):
        rows = grouped[relation_type][:]
        generator.shuffle(rows)
        sampled.extend(rows[:per_type])
        leftovers.extend(rows[per_type:])
    generator.shuffle(leftovers)
    sampled.extend(leftovers[: max(0, target - len(sampled))])
    return sampled[:target]


def annotation_rows(relations: list[Relation], evidence_sentences: dict[str, str]) -> list[dict[str, str]]:
    rows = []
    for relation in relations:
        evidence_id = relation.evidence_refs[0] if relation.evidence_refs else ""
        rows.append(
            {
                "candidate_id": relation.edge_id,
                "relation_type": str(relation.relation_type),
                "head": relation.source_id,
                "tail": relation.target_id,
                "evidence_sentence": evidence_sentences.get(evidence_id, ""),
                "source_url": relation.source_urls[0] if relation.source_urls else "",
                "source_section": "",
                "label": "",
                "reviewer": "",
                "reason": "",
            }
        )
    return rows

