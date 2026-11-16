from pathlib import Path

from football_kg.models.entity import Entity
from football_kg.models.evidence import Evidence
from football_kg.models.relation import Relation
from football_kg.storage.parquet_store import write_table


EVIDENCE_REVIEW_COLUMNS = (
    "relation_type",
    "verification_status",
    "source_name",
    "target_name",
    "context_club_name",
    "context_person_name",
    "confidence_tier",
    "method",
    "matched_rules",
    "rejection_reason",
    "section",
    "sentence",
    "source_url",
    "evidence_id",
    "edge_id",
    "source_id",
    "target_id",
    "context_club_id",
    "context_person_id",
    "page_id",
    "revision_id",
    "char_start",
    "char_end",
    "evidence_missing",
)


def build_evidence_review_rows(
    entities: list[Entity],
    relations: list[Relation],
    evidence: list[Evidence],
) -> list[dict[str, object]]:
    """Flatten relation-to-evidence references into a human-readable audit table."""
    names = {entity.entity_id: entity.name for entity in entities}
    evidence_by_id = {row.evidence_id: row for row in evidence}
    rows: list[dict[str, object]] = []
    for relation in relations:
        for evidence_id in relation.evidence_refs or [None]:
            item = evidence_by_id.get(evidence_id) if evidence_id else None
            rows.append(
                {
                    "relation_type": str(relation.relation_type),
                    "verification_status": str(relation.verification_status),
                    "source_name": names.get(relation.source_id, ""),
                    "target_name": names.get(relation.target_id, ""),
                    "context_club_name": names.get(relation.context_club_id or "", ""),
                    "context_person_name": names.get(relation.context_person_id or "", ""),
                    "confidence_tier": str(relation.confidence_tier),
                    "method": relation.method,
                    "matched_rules": " | ".join(relation.rule_ids),
                    "rejection_reason": relation.rejection_reason or "",
                    "section": item.section if item else "",
                    "sentence": item.sentence if item else "",
                    "source_url": item.source_url if item else "",
                    "evidence_id": evidence_id or "",
                    "edge_id": relation.edge_id or "",
                    "source_id": relation.source_id,
                    "target_id": relation.target_id,
                    "context_club_id": relation.context_club_id or "",
                    "context_person_id": relation.context_person_id or "",
                    "page_id": item.page_id if item else "",
                    "revision_id": item.revision_id if item else "",
                    "char_start": item.char_start if item else None,
                    "char_end": item.char_end if item else None,
                    "evidence_missing": item is None,
                }
            )
    status_order = {"accepted": 0, "reviewed": 1, "candidate": 2, "rejected": 3}
    rows.sort(
        key=lambda row: (
            str(row["relation_type"]),
            status_order.get(str(row["verification_status"]), 9),
            str(row["source_name"]),
            str(row["target_name"]),
            str(row["evidence_id"]),
        )
    )
    return rows


def export_evidence_review(
    entities: list[Entity],
    relations: list[Relation],
    evidence: list[Evidence],
    output_dir: str | Path,
    formats: tuple[str, ...] = ("parquet", "csv"),
) -> list[Path]:
    rows = build_evidence_review_rows(entities, relations, evidence)
    output_dir = Path(output_dir)
    views = {
        "evidence_review": rows,
        "evidence_conflicted_with": [
            row for row in rows if row["relation_type"] == "CONFLICTED_WITH"
        ],
        "evidence_tactically_influenced_by": [
            row
            for row in rows
            if row["relation_type"] == "TACTICALLY_INFLUENCED_BY"
        ],
    }
    return [
        write_table(
            view_rows,
            output_dir / f"{name}.{suffix}",
            columns=EVIDENCE_REVIEW_COLUMNS,
        )
        for name, view_rows in views.items()
        for suffix in formats
    ]


def export_graph(
    entities: list[Entity],
    relations: list[Relation],
    evidence: list[Evidence],
    output_dir: str | Path,
    formats: tuple[str, ...] = ("parquet", "csv"),
) -> list[Path]:
    output_dir = Path(output_dir)
    written: list[Path] = []
    for suffix in formats:
        written.extend(
            [
                write_table(entities, output_dir / f"nodes.{suffix}", model=Entity),
                write_table(relations, output_dir / f"edges.{suffix}", model=Relation),
                write_table(evidence, output_dir / f"evidence.{suffix}", model=Evidence),
            ]
        )
    return written
