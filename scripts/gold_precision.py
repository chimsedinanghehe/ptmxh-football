"""Build and score a small human-labelled gold set for edge precision.

    python scripts/gold_precision.py sample            # -> data/evaluation/gold_precision.csv
    python scripts/gold_precision.py report            # -> outputs/evaluation/gold_precision_report.json

The sample is stratified by relation type, so the plain mean over the sample over-weights rare
types. The report therefore gives per-type precision, macro precision, and a micro precision
re-weighted by each type's share of the graph. When the gpt-4o-mini audit covered an edge, the
report also measures how often that LLM verdict agrees with the human label (Cohen's kappa).
"""

import argparse
import json
from pathlib import Path

import pandas as pd

from football_kg.evaluation.precision_report import wilson_interval

EDGES = Path("data/processed/edges.parquet")
NODES = Path("data/processed/nodes.parquet")
EVIDENCE = Path("data/processed/evidence.parquet")
AUDIT = Path("outputs/audit/edge_audit_results.csv")
GOLD = Path("data/evaluation/gold_precision.csv")
REPORT = Path("outputs/evaluation/gold_precision_report.json")

LABELS = {"correct", "incorrect", "uncertain"}
ERROR_TYPES = {"", "wrong_entity", "wrong_direction", "wrong_time", "not_supported", "other"}


def _years(row: pd.Series) -> str:
    if len(row.seasons):
        return ", ".join(row.seasons)
    start = "" if pd.isna(row.start_year) else str(int(row.start_year))
    end = "" if pd.isna(row.end_year) else str(int(row.end_year))
    return f"{start}-{end}" if start or end else ""


def sample(per_type: int, big_type_size: int, seed: int, show_llm: bool, output: Path) -> None:
    if output.exists():
        raise SystemExit(f"{output} exists; delete it first so labels are never overwritten")
    edges = pd.read_parquet(EDGES)
    names = pd.read_parquet(NODES).set_index("entity_id")["name"].to_dict()
    evidence = pd.read_parquet(EVIDENCE).set_index("evidence_id")

    counts = edges.relation_type.value_counts()
    picked = []
    for relation_type, total in counts.items():
        n = big_type_size if total >= 1000 else per_type
        group = edges[edges.relation_type == relation_type]
        picked.append(group.sample(n=min(n, total), random_state=seed))
    chosen = pd.concat(picked).sample(frac=1, random_state=seed)  # shuffle so types interleave

    rows = []
    for row in chosen.itertuples(index=False):
        refs = [ref for ref in row.evidence_refs if ref in evidence.index][:2]
        rows.append(
            {
                "candidate_id": row.edge_id,
                "relation_type": row.relation_type,
                "head_name": names.get(row.source_id, row.source_id),
                "tail_name": names.get(row.target_id, row.target_id),
                "context_club": names.get(row.context_club_id, "") if row.context_club_id else "",
                "time": _years(row),
                "method": row.method,
                "evidence_section": " | ".join(evidence.loc[refs, "section"]),
                "evidence_sentence": " | ".join(evidence.loc[refs, "sentence"]),
                "source_url": row.source_urls[0] if len(row.source_urls) else "",
                "label": "",
                "error_type": "",
                "reviewer": "",
                "reason": "",
                "head": row.source_id,
                "tail": row.target_id,
            }
        )
    frame = pd.DataFrame(rows)
    if show_llm:
        audit = pd.read_csv(AUDIT, usecols=["edge_id", "verdict", "reason"])
        audit = audit.rename(columns={"edge_id": "candidate_id", "verdict": "llm_verdict", "reason": "llm_reason"})
        frame = frame.merge(audit, on="candidate_id", how="left")
    output.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(output, index=False, encoding="utf-8-sig")
    print(f"Wrote {len(frame)} rows -> {output}")
    print(frame.relation_type.value_counts().to_string())


def _precision(group: pd.DataFrame) -> dict[str, object]:
    correct = int((group.label == "correct").sum())
    interval = wilson_interval(correct, len(group))
    return {
        "correct": correct,
        "evaluated": len(group),
        "precision": round(correct / len(group), 4),
        "wilson_95": [round(x, 4) for x in interval] if interval else None,
    }


def _kappa(a: pd.Series, b: pd.Series) -> float | None:
    if len(a) == 0:
        return None
    observed = float((a == b).mean())
    categories = set(a) | set(b)
    expected = sum(float((a == c).mean()) * float((b == c).mean()) for c in categories)
    return None if expected == 1 else round((observed - expected) / (1 - expected), 4)


def report(gold: Path, uncertain_as_error: bool, output: Path) -> None:
    frame = pd.read_csv(gold, keep_default_na=False)
    bad_labels = set(frame.label) - LABELS - {""}
    bad_errors = set(frame.error_type) - ERROR_TYPES
    if bad_labels or bad_errors:
        raise SystemExit(f"invalid label {sorted(bad_labels)} / error_type {sorted(bad_errors)}")
    labelled = frame[frame.label != ""]
    evaluated = labelled if uncertain_as_error else labelled[labelled.label != "uncertain"]

    per_type = {t: _precision(g) for t, g in evaluated.groupby("relation_type")}
    population = pd.read_parquet(EDGES).relation_type.value_counts()
    weights = population[list(per_type)] / population[list(per_type)].sum()
    weighted = sum(weights[t] * per_type[t]["precision"] for t in per_type)

    audit = pd.read_csv(AUDIT, usecols=["edge_id", "verdict"])
    joined = labelled.merge(audit, left_on="candidate_id", right_on="edge_id")
    human, llm = joined.label, joined.verdict.str.lower()

    result = {
        "gold_file": str(gold),
        "labelled": len(labelled),
        "unlabelled": int((frame.label == "").sum()),
        "uncertain": int((labelled.label == "uncertain").sum()),
        "uncertain_policy": "count_as_error" if uncertain_as_error else "exclude",
        "micro_precision_weighted_by_graph": round(float(weighted), 4) if per_type else None,
        "macro_precision": round(sum(v["precision"] for v in per_type.values()) / len(per_type), 4)
        if per_type
        else None,
        "sample_precision_unweighted": _precision(evaluated) if len(evaluated) else None,
        "per_type": per_type,
        "per_method": {m: _precision(g) for m, g in evaluated.groupby("method")},
        "error_types": labelled[labelled.label == "incorrect"].error_type.value_counts().to_dict(),
        "llm_judge_agreement": {
            "edges_with_llm_verdict": len(joined),
            "accuracy": round(float((human == llm).mean()), 4) if len(joined) else None,
            "cohen_kappa": _kappa(human, llm),
            "confusion_human_x_llm": pd.crosstab(human, llm).to_dict(),
        },
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))


def spotcheck(spot: Path, gold: Path) -> None:
    """Agreement between the human spot-check labels and the labels in the gold file."""
    human = pd.read_csv(spot, keep_default_na=False)
    human = human[human.human_label != ""]
    if set(human.human_label) - LABELS:
        raise SystemExit(f"invalid human_label {sorted(set(human.human_label) - LABELS)}")
    joined = human.merge(pd.read_csv(gold, keep_default_na=False), on="candidate_id")
    result = {
        "checked": len(joined),
        "accuracy": round(float((joined.human_label == joined.label).mean()), 4) if len(joined) else None,
        "cohen_kappa": _kappa(joined.human_label, joined.label),
        "disagreements": joined.loc[
            joined.human_label != joined.label, ["candidate_id", "human_label", "label", "human_note"]
        ].to_dict("records"),
    }
    print(json.dumps(result, indent=2, ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("sample")
    s.add_argument("--per-type", type=int, default=20)
    s.add_argument("--big-type-size", type=int, default=30, help="sample size for types with >=1000 edges")
    s.add_argument("--seed", type=int, default=42)
    s.add_argument("--show-llm", action="store_true", help="add the gpt-4o-mini verdict (biases the human; kappa becomes meaningless)")
    s.add_argument("--output", type=Path, default=GOLD)
    r = sub.add_parser("report")
    r.add_argument("--gold", type=Path, default=GOLD)
    r.add_argument("--exclude-uncertain", action="store_true")
    r.add_argument("--output", type=Path, default=REPORT)
    c = sub.add_parser("spotcheck")
    c.add_argument("--spot", type=Path, default=Path("data/evaluation/gold_precision_spotcheck.csv"))
    c.add_argument("--gold", type=Path, default=Path("data/evaluation/gold_precision_claude.csv"))
    args = parser.parse_args()
    if args.command == "sample":
        sample(args.per_type, args.big_type_size, args.seed, args.show_llm, args.output)
    elif args.command == "spotcheck":
        spotcheck(args.spot, args.gold)
    else:
        report(args.gold, not args.exclude_uncertain, args.output)


if __name__ == "__main__":
    main()
