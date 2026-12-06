from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Iterable

import pandas as pd

from football_kg.evaluation.precision_report import wilson_interval
from football_kg.extraction.quality_gates import validate_graph
from football_kg.models.entity import Entity
from football_kg.models.evidence import Evidence
from football_kg.models.relation import Relation


TRIPLE_COLUMNS = ("head", "relation_type", "tail")
NER_COLUMNS = ("document_id", "start", "end", "entity_type")


def _standardize_triples(frame: pd.DataFrame) -> pd.DataFrame:
    renamed = frame.rename(columns={"source_id": "head", "target_id": "tail"})
    missing = set(TRIPLE_COLUMNS) - set(renamed.columns)
    if missing:
        raise ValueError(f"relation file missing columns: {sorted(missing)}")
    result = renamed[list(TRIPLE_COLUMNS)].fillna("").astype(str)
    for column in TRIPLE_COLUMNS:
        result[column] = result[column].str.strip()
    return result[(result != "").all(axis=1)].drop_duplicates()


def _rows_as_set(frame: pd.DataFrame, columns: Iterable[str]) -> set[tuple[str, ...]]:
    return {tuple(str(value) for value in row) for row in frame[list(columns)].itertuples(index=False, name=None)}


def _safe_ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _f1(precision: float | None, recall: float | None) -> float | None:
    if precision is None or recall is None or precision + recall == 0:
        return None
    return 2 * precision * recall / (precision + recall)


def relation_extraction_metrics(
    gold_frame: pd.DataFrame, predicted_frame: pd.DataFrame
) -> dict[str, object]:
    gold = _standardize_triples(gold_frame)
    predicted = _standardize_triples(predicted_frame)
    gold_set = _rows_as_set(gold, TRIPLE_COLUMNS)
    predicted_set = _rows_as_set(predicted, TRIPLE_COLUMNS)
    relation_types = sorted({row[1] for row in gold_set | predicted_set})

    per_type: dict[str, dict[str, int | float | list[float] | None]] = {}
    total_tp = total_fp = total_fn = 0
    for relation_type in relation_types:
        gold_type = {row for row in gold_set if row[1] == relation_type}
        predicted_type = {row for row in predicted_set if row[1] == relation_type}
        tp = len(gold_type & predicted_type)
        fp = len(predicted_type - gold_type)
        fn = len(gold_type - predicted_type)
        precision = _safe_ratio(tp, tp + fp)
        recall = _safe_ratio(tp, tp + fn)
        interval = wilson_interval(tp, tp + fp)
        per_type[relation_type] = {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "gold": len(gold_type),
            "predicted": len(predicted_type),
            "precision": precision,
            "recall": recall,
            "f1": _f1(precision, recall),
            "precision_wilson_95": list(interval) if interval else None,
        }
        total_tp += tp
        total_fp += fp
        total_fn += fn

    micro_precision = _safe_ratio(total_tp, total_tp + total_fp)
    micro_recall = _safe_ratio(total_tp, total_tp + total_fn)
    valid_rows = [row for row in per_type.values() if row["f1"] is not None]
    macro = {
        metric: (
            sum(float(row[metric]) for row in valid_rows if row[metric] is not None)
            / sum(row[metric] is not None for row in valid_rows)
            if any(row[metric] is not None for row in valid_rows)
            else None
        )
        for metric in ("precision", "recall", "f1")
    }
    interval = wilson_interval(total_tp, total_tp + total_fp)
    return {
        "gold_triples": len(gold_set),
        "predicted_triples": len(predicted_set),
        "tp": total_tp,
        "fp": total_fp,
        "fn": total_fn,
        "micro_precision": micro_precision,
        "micro_recall": micro_recall,
        "micro_f1": _f1(micro_precision, micro_recall),
        "micro_precision_wilson_95": list(interval) if interval else None,
        "macro_precision": macro["precision"],
        "macro_recall": macro["recall"],
        "macro_f1": macro["f1"],
        "per_type": per_type,
    }


def ner_metrics(gold_frame: pd.DataFrame, predicted_frame: pd.DataFrame) -> dict[str, object]:
    for label, frame in (("gold", gold_frame), ("prediction", predicted_frame)):
        missing = set(NER_COLUMNS) - set(frame.columns)
        if missing:
            raise ValueError(f"{label} NER file missing columns: {sorted(missing)}")
    gold = _rows_as_set(gold_frame.fillna(""), NER_COLUMNS)
    predicted = _rows_as_set(predicted_frame.fillna(""), NER_COLUMNS)
    tp = len(gold & predicted)
    fp = len(predicted - gold)
    fn = len(gold - predicted)
    precision = _safe_ratio(tp, tp + fp)
    recall = _safe_ratio(tp, tp + fn)
    return {
        "matching": "exact_span_and_type",
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": precision,
        "recall": recall,
        "f1": _f1(precision, recall),
    }


def entity_linking_metrics(frame: pd.DataFrame) -> dict[str, object]:
    required = {"gold_entity_id", "predicted_entity_id"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"entity-link file missing columns: {sorted(missing)}")
    rows = frame.fillna("").copy()
    total = len(rows)
    resolved = rows["predicted_entity_id"].astype(str).str.strip() != ""
    correct = rows["gold_entity_id"].astype(str) == rows["predicted_entity_id"].astype(str)
    return {
        "mentions": total,
        "resolved": int(resolved.sum()),
        "correct": int(correct.sum()),
        "coverage": _safe_ratio(int(resolved.sum()), total),
        "accuracy_all_mentions": _safe_ratio(int(correct.sum()), total),
        "accuracy_resolved": _safe_ratio(int((correct & resolved).sum()), int(resolved.sum())),
    }


def schema_quality_metrics(
    entities: list[Entity], relations: list[Relation], evidence: list[Evidence]
) -> dict[str, object]:
    validation = validate_graph(entities, relations, evidence)
    reasons = Counter(error["reason"] for error in validation["errors"])
    invalid_edges = {error["edge_id"] for error in validation["errors"]}
    valid_classes = sum(str(entity.entity_type) in {"Person", "Club"} for entity in entities)
    evidence_covered = sum(bool(edge.evidence_refs or edge.derived_from) for edge in relations)
    triple_counts = Counter(
        (edge.source_id, str(edge.relation_type), edge.target_id) for edge in relations
    )
    repeated_spo_rows = sum(count - 1 for count in triple_counts.values() if count > 1)
    wikidata_counts = Counter(entity.wikidata_id for entity in entities if entity.wikidata_id)
    duplicate_wikidata = sum(count - 1 for count in wikidata_counts.values() if count > 1)
    return {
        "entities": len(entities),
        "relations": len(relations),
        "evidence": len(evidence),
        "valid": validation["valid"],
        "class_assignment_rate": _safe_ratio(valid_classes, len(entities)),
        "schema_compliance_rate": _safe_ratio(len(relations) - len(invalid_edges), len(relations)),
        "evidence_coverage_rate": _safe_ratio(evidence_covered, len(relations)),
        "invalid_edges": len(invalid_edges),
        "violations_by_reason": dict(sorted(reasons.items())),
        "unique_spo_triples": len(triple_counts),
        "repeated_spo_rows": repeated_spo_rows,
        "repeated_spo_note": (
            "Repeated source-predicate-object rows are duplicate candidates, not automatic "
            "errors; temporal spells and distinct evidence may be legitimate."
        ),
        "duplicate_wikidata_entities": duplicate_wikidata,
    }


def per_type_frame(report: dict[str, object]) -> pd.DataFrame:
    rows = []
    for relation_type, metrics in report.get("per_type", {}).items():
        rows.append({"relation_type": relation_type, **metrics})
    return pd.DataFrame(rows)


def read_csv(path: str | Path) -> pd.DataFrame:
    return pd.read_csv(path, keep_default_na=False)
