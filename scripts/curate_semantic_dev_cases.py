"""One-time, deterministic shortlist for the Full Semantic Audit development set.

The shortlist requires evidence review before its labels become test expectations.
It excludes source pages reserved by the transfer audit holdout split.
"""

from __future__ import annotations

import hashlib
import runpy
import csv
import sys
import re
from collections import defaultdict
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "data/snapshots/2fa6c9e36b8c5147"
AUDIT = ROOT / "outputs/audit/edge_audit_results.csv"


def main() -> None:
    audit = pd.read_csv(AUDIT).fillna("")
    edges = pd.read_parquet(SNAPSHOT / "edges.parquet")
    evidence = pd.read_parquet(SNAPSHOT / "evidence.parquet")
    candidates = audit.merge(
        edges[["edge_id", "evidence_refs", "source_urls", "seasons"]].rename(
            columns={"seasons": "edge_seasons"}
        ),
        on="edge_id",
        how="inner",
    )
    by_evidence = dict(zip(evidence.evidence_id, evidence.sentence))
    is_holdout_page = runpy.run_path(
        str(ROOT / "tests/test_audit_transfer_arguments_sample.py")
    )["is_holdout_page"]
    candidates = candidates[
        candidates.source_urls.map(
            lambda urls: bool(len(urls))
            and all(not is_holdout_page(str(url)) for url in urls)
        )
    ].copy()
    candidates["sentence"] = candidates.evidence_refs.map(
        lambda refs: " | ".join(str(by_evidence.get(ref, "")) for ref in refs)
    )

    career: dict[tuple[str, str], list[tuple[int, int]]] = defaultdict(list)
    for row in edges[edges.relation_type.isin(["PLAYED_FOR", "LOANED_TO"])].itertuples():
        if pd.notna(row.start_year) and pd.notna(row.end_year):
            career[(row.source_id, row.target_id)].append(
                (int(row.start_year), int(row.end_year))
            )

    def temporal_overlap(row: pd.Series) -> bool | None:
        source = career.get((row.source_id, row.context_club_id), [])
        target = career.get((row.target_id, row.context_club_id), [])
        seasons = [
            int(season[:4])
            for season in row.edge_seasons
            if isinstance(season, str) and season[:4].isdigit()
        ]
        if not source or not target or not seasons:
            return None
        return any(
            a <= season <= b and c <= season <= d
            for a, b in source
            for c, d in target
            for season in seasons
        )

    candidates["temporal_overlap"] = candidates.apply(temporal_overlap, axis=1)
    def strict_disjoint(row: pd.Series) -> bool:
        source = career.get((row.source_id, row.context_club_id), [])
        target = career.get((row.target_id, row.context_club_id), [])
        return bool(source and target) and all(
            source_end < target_start or target_end < source_start
            for source_start, source_end in source
            for target_start, target_end in target
        )

    candidates["strict_disjoint"] = candidates.apply(strict_disjoint, axis=1)
    used_edges: set[str] = set()
    used_pages: set[str] = set()
    picked: list[tuple[str, str, pd.Series]] = []

    def pick(group: str, label: str, mask: pd.Series, count: int) -> None:
        pool = candidates[mask].copy()
        pool["rank"] = pool.edge_id.map(
            lambda edge_id: hashlib.sha256(
                f"semantic-dev-150:{group}:{edge_id}".encode()
            ).hexdigest()
        )
        selected = 0
        for _, row in pool.sort_values("rank").iterrows():
            page = str(row.source_urls[0])
            if row.edge_id in used_edges or page in used_pages:
                continue
            picked.append((group, label, row))
            used_edges.add(row.edge_id)
            used_pages.add(page)
            selected += 1
            if selected == count:
                break
        print(group, label, selected, "/", count)

    text = (candidates.method == "spacy_matcher") & candidates.sentence.str.len().between(55, 350)
    direct = candidates.sentence.str.contains(
        r"joined|signed|played for|appointed|manager|loaned|transferred",
        case=False,
        regex=True,
    )
    correct = candidates.verdict == "Correct"
    incorrect = candidates.verdict == "Incorrect"
    move_sentence = (
        ((candidates.relation_type == "TRANSFERRED_TO") & candidates.sentence.str.contains(r"joined|signed|transferred", case=False, regex=True) & ~candidates.sentence.str.contains(r"on loan|loan deal|loan spell|loan move", case=False, regex=True))
        | ((candidates.relation_type == "LOANED_TO") & candidates.sentence.str.contains(r"on loan|loan deal|loan spell|loan move", case=False, regex=True))
        | ((candidates.relation_type == "MANAGED_CLUB") & candidates.sentence.str.contains(r"appointed manager|managed|became manager", case=False, regex=True))
        | ((candidates.relation_type == "PLAYED_FOR") & candidates.sentence.str.contains(r"played for|made .* appearances", case=False, regex=True))
    )
    excluded = candidates.edge_id.str.startswith(("e6480d1f77cf", "4e4fc7362205", "7160803662f9", "53df9b42d57f", "faedcef97b6a", "3d6a30661a03", "801ec9dcf842", "544f5c632a79", "0af5ab364da6", "d000297a2edc", "69af5ea2b09e", "a9600e34debd", "0b2224625fda"))
    temporal_excluded = candidates.edge_id.str.startswith(
        ("29566d43ab6d", "84cab60f8b2e")
    )

    pick("temporal", "supported", (candidates.relation_type == "TEAMMATE_OF") & correct & candidates.temporal_overlap.eq(True), 15)
    pick("temporal", "unsupported", (candidates.relation_type == "TEAMMATE_OF") & incorrect & candidates.strict_disjoint & ~temporal_excluded, 4)
    # These two WBA season tables explicitly place one player among departures
    # before the other player's arrival, despite sharing a season page.
    for prefix in ("63c288ba0d", "69d608b9b6"):
        rows = candidates[candidates.edge_id.str.startswith(prefix)]
        if len(rows) != 1 or rows.iloc[0].edge_id in used_edges:
            raise ValueError(f"Temporal case missing or duplicated: {prefix}")
        row = rows.iloc[0]
        picked.append(("temporal", "unsupported", row))
        used_edges.add(row.edge_id)
        used_pages.add(str(row.source_urls[0]))
    pick("temporal", "undetermined", (candidates.relation_type == "TEAMMATE_OF") & incorrect & candidates.temporal_overlap.eq(False) & ~candidates.strict_disjoint, 9)
    pick("context", "supported", text & correct & direct & move_sentence & ~excluded, 14)
    pick("context", "unsupported", text & incorrect & (candidates.error_category == "false_positive_context") & ~excluded, 16)
    pick("entity", "supported", text & correct & direct & move_sentence, 10)
    season_target = candidates.target_name.str.contains(r"\bseason\b", case=False, regex=True)
    pick("entity", "unsupported", incorrect & (candidates.error_category == "wrong_entity") & ((candidates.method == "spacy_matcher") | season_target) & ~excluded, 14)
    role_cue = candidates.sentence.str.contains(r"loan|permanent|manager|coach|senior|first.team|reserve|youth|academy|junior", case=False, regex=True)
    pick("role", "supported", text & correct & direct & role_cue & move_sentence, 10)
    pick("role", "unsupported", text & incorrect & (candidates.error_category == "role_mismatch") & role_cue & ~excluded, 12)
    pick("evidence", "supported", text & correct & direct, 5)
    pick("evidence", "undetermined", (candidates.verdict == "Uncertain") & candidates.sentence.str.startswith("Career table for "), 5)

    # Both directions are present in the audited graph. The quoted sentences
    # establish which direction is supported in each real event.
    direction_cases = {
        "12a08fc788": "supported",
        "22f981e177": "unsupported",
        "41951c8fa5": "supported",
        "598383d0a0": "supported",
        "0aba5e469b": "supported",
        "75f9c449d2": "unsupported",
        "a02143186c": "unsupported",
        "e00bf7d572": "supported",
        "0bc9e02486": "supported",
        "e5996f558c": "undetermined",
    }
    for prefix, label in direction_cases.items():
        rows = candidates[candidates.edge_id.str.startswith(prefix)]
        if len(rows) != 1:
            raise ValueError(f"Direction case is missing or reserved: {prefix}")
        row = rows.iloc[0]
        if row.edge_id in used_edges:
            raise ValueError(f"Direction case was already selected: {prefix}")
        picked.append(("direction_duplicate", label, row))
        used_edges.add(row.edge_id)

    # The audit's temporal labels are not gold: several "Correct" pairs come
    # only from departures, loans, or reserve tables in the cached revision.
    temporal_review = {
        "a7cf2af1bd2b": "undetermined",
        "f06ef40d2e89": "undetermined",
        "a02decbb0204": "unsupported",
        "ee8c6c5f46f2": "unsupported",
        "696cc901a2ad": "undetermined",
        "52166ddfd4e1": "undetermined",
        "bf85f1d5a1c6": "undetermined",
        "88f4a4155ca8": "undetermined",
        "19a58c0d6af8": "unsupported",
    }
    picked = [
        (
            group,
            temporal_review.get(str(row.edge_id)[:12], label)
            if group == "temporal"
            else label,
            row,
        )
        for group, label, row in picked
    ]
    print("TOTAL", len(picked))
    for group, label, row in picked:
        sentence = row.sentence.replace("\n", " ")[:160]
        print(group, label, row.edge_id[:12], row.relation_type, row.source_name, "->", row.target_name, "::", sentence)

    if "--write" in sys.argv:
        destination = ROOT / "tests/fixtures/full_semantic_audit_dev.csv"
        with destination.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=[
                "group", "expected", "edge_id", "relation_type", "source_id",
                "source_name", "target_id", "target_name", "context_club_id",
                "seasons", "evidence_season", "method", "evidence_id", "source_url", "sentence",
                "audit_verdict", "audit_reason",
            ])
            writer.writeheader()
            for group, label, row in picked:
                evidence_id = str(row.evidence_refs[0])
                first_evidence = evidence[evidence.evidence_id == evidence_id].iloc[0]
                writer.writerow({
                    "group": group,
                    "expected": label,
                    "edge_id": row.edge_id,
                    "relation_type": row.relation_type,
                    "source_id": row.source_id,
                    "source_name": row.source_name,
                    "target_id": row.target_id,
                    "target_name": row.target_name,
                    "context_club_id": row.context_club_id,
                    "seasons": "|".join(str(season) for season in row.edge_seasons),
                    "evidence_season": (
                        re.search(r"\b\d{4}/\d{2}\b", str(first_evidence.sentence)).group()
                        if group == "temporal"
                        else ""
                    ),
                    "method": row.method,
                    "evidence_id": evidence_id,
                    "source_url": first_evidence.source_url,
                    "sentence": first_evidence.sentence,
                    "audit_verdict": row.verdict,
                    "audit_reason": row.reason,
                })
        print("WROTE", destination)


if __name__ == "__main__":
    main()
