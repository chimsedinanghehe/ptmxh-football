"""150 real-evidence development cases from the frozen Full Semantic Audit.

The 24 transfer cases in test_audit_transfer_arguments_sample.py count toward
the same development set. This file adds 126 distinct audited graph candidates.
"Unsupported" means the original claim conflicts with the cited evidence.
"Undetermined" means the exported evidence does not establish the claim;
it requires review rather than a factual false label. Both states should not
be accepted with the cited provenance until the graph is rebuilt.
"""

from __future__ import annotations

import csv
import os
import runpy
from collections import Counter
from pathlib import Path
from urllib.parse import unquote

import pandas as pd
import pytest

from football_kg.extraction.text_relations import TextRelationExtractor
from football_kg.models.entity import Entity


ROOT = Path(__file__).resolve().parents[1]
AUDITED_SNAPSHOT = ROOT / "data/snapshots/2fa6c9e36b8c5147"
FIXTURE = ROOT / "tests/fixtures/full_semantic_audit_dev.csv"
TRANSFER_CASES = runpy.run_path(
    str(ROOT / "tests/test_audit_transfer_arguments_sample.py")
)
with FIXTURE.open(encoding="utf-8", newline="") as stream:
    CASES = tuple(csv.DictReader(stream))


@pytest.fixture(scope="module")
def audited_tables() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    return (
        pd.read_parquet(AUDITED_SNAPSHOT / "nodes.parquet"),
        pd.read_parquet(AUDITED_SNAPSHOT / "edges.parquet"),
        pd.read_parquet(AUDITED_SNAPSHOT / "evidence.parquet"),
    )


@pytest.fixture(scope="module")
def current_edges() -> pd.DataFrame:
    target = Path(os.environ.get("FOOTBALL_KG_EVAL_SNAPSHOT", AUDITED_SNAPSHOT))
    return pd.read_parquet(target / "edges.parquet")


@pytest.fixture(scope="module")
def text_extractor(audited_tables: tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]) -> TextRelationExtractor:
    nodes, _, _ = audited_tables
    entities = []
    for row in nodes.to_dict("records"):
        row["aliases"] = list(row["aliases"])
        row["roles"] = list(row["roles"])
        entities.append(Entity.model_validate(row))
    return TextRelationExtractor(entities)


def _accepted(rows: list[object]) -> bool:
    return any(str(row.verification_status) in {"accepted", "reviewed"} for row in rows)


def test_development_set_has_150_cases_and_frozen_holdout() -> None:
    old_cases = TRANSFER_CASES["CASES"]
    assert len(old_cases) == 24
    assert len(CASES) == 126
    old_groups = {
        "actor": "entity",
        "destination": "entity",
        "completion": "context",
        "move_kind": "role",
        "boundary": "role",
    }
    counts = Counter(case["group"] for case in CASES)
    counts.update(old_groups[case.group] for case in old_cases)
    assert counts == {
        "temporal": 30,
        "context": 35,
        "entity": 35,
        "role": 30,
        "evidence": 10,
        "direction_duplicate": 10,
    }
    assert len({case["edge_id"] for case in CASES}) == len(CASES)
    transfer_pairs = {(case.source_id, case.target_id) for case in old_cases}
    assert not transfer_pairs.intersection(
        (case["source_id"], case["target_id"]) for case in CASES
    )
    assert {case["expected"] for case in CASES} == {
        "supported", "unsupported", "undetermined"
    }
    assert all(
        not TRANSFER_CASES["is_holdout_page"](case["source_url"])
        for case in CASES
    )


def is_holdout_edge(
    relation_type: str, source_id: str, target_id: str, source_urls: list[str]
) -> bool:
    """Reserve unseen pages and exclude development endpoint pairs from scoring."""
    development_keys = {
        (case["relation_type"], case["source_id"], case["target_id"])
        for case in CASES
    }
    development_keys.update(
        ("TRANSFERRED_TO", case.source_id, case.target_id)
        for case in TRANSFER_CASES["CASES"]
    )
    return (
        bool(source_urls)
        and (relation_type, source_id, target_id) not in development_keys
        and all(
            TRANSFER_CASES["is_holdout_page"](str(url))
            for url in source_urls
        )
    )


@pytest.mark.parametrize("case", CASES, ids=lambda case: f"{case['group']}:{case['edge_id'][:12]}")
def test_development_case_has_exact_source_evidence(
    case: dict[str, str],
    audited_tables: tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame],
) -> None:
    nodes, edges, evidence = audited_tables
    edge = edges.loc[edges.edge_id == case["edge_id"]]
    assert len(edge) == 1
    row = edge.iloc[0]
    assert (row.relation_type, row.source_id, row.target_id) == (
        case["relation_type"], case["source_id"], case["target_id"]
    )
    assert case["evidence_id"] in row.evidence_refs
    assert all(
        not TRANSFER_CASES["is_holdout_page"](str(url))
        for url in row.source_urls
    )
    source = nodes.loc[nodes.entity_id == case["source_id"]].iloc[0]
    target = nodes.loc[nodes.entity_id == case["target_id"]].iloc[0]
    assert source["name"] == case["source_name"]
    assert target["name"] == case["target_name"]
    item = evidence.loc[evidence.evidence_id == case["evidence_id"]].iloc[0]
    assert (item.source_url, item.sentence) == (case["source_url"], case["sentence"])


@pytest.mark.parametrize("case", CASES, ids=lambda case: f"{case['group']}:{case['edge_id'][:12]}")
def test_development_case_semantics_in_graph(
    case: dict[str, str], current_edges: pd.DataFrame
) -> None:
    """Fail when an audited bad/unsupported provenance remains accepted."""
    matching = current_edges[
        (current_edges.relation_type == case["relation_type"])
        & (current_edges.source_id == case["source_id"])
        & (current_edges.target_id == case["target_id"])
    ]
    matching = matching.loc[
        matching["evidence_refs"]
        .map(lambda refs: case["evidence_id"] in refs)
        .astype(bool)
    ]
    if case["context_club_id"]:
        matching = matching[matching.context_club_id == case["context_club_id"]]
    if case["group"] == "temporal":
        assert case["evidence_season"] in case["seasons"].split("|")
        matching = matching.loc[
            matching["seasons"]
            .map(lambda values: case["evidence_season"] in values)
            .astype(bool)
        ]
    accepted = matching[matching.verification_status.isin(["accepted", "reviewed"])]
    if case["expected"] == "supported":
        assert not accepted.empty, case["edge_id"]
    else:
        assert accepted.empty, (
            case["edge_id"], case["expected"], case["sentence"]
        )


TEXT_CASES = tuple(case for case in CASES if case["method"] == "spacy_matcher")


@pytest.mark.parametrize("case", TEXT_CASES, ids=lambda case: f"{case['group']}:{case['edge_id'][:12]}")
def test_development_case_text_extraction(
    case: dict[str, str], text_extractor: TextRelationExtractor
) -> None:
    page_title = unquote(case["source_url"].rsplit("/", 1)[-1]).replace("_", " ")
    rows, _ = text_extractor.extract(
        case["sentence"],
        case["source_url"],
        page_title=page_title,
        source_type="wikipedia",
    )
    matching = [
        row for row in rows
        if str(row.relation_type) == case["relation_type"]
        and row.source_id == case["source_id"]
        and row.target_id == case["target_id"]
    ]
    if case["expected"] == "supported":
        assert _accepted(matching), case["edge_id"]
    else:
        assert not _accepted(matching), (
            case["edge_id"], case["expected"], case["sentence"]
        )
