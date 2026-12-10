import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from football_kg.analysis.statistics import build_graph_summary, relation_summary
from football_kg.extraction.coach_player_inference import infer_coached_players
from football_kg.extraction.deduplicator import deduplicate_relations
from football_kg.extraction.export_graph import export_graph
from football_kg.extraction.quality_gates import accepted_relations, validate_graph
from football_kg.extraction.teammate_inference import infer_teammates
from football_kg.extraction.text_relations import TextRelationExtractor
from football_kg.models.entity import Entity
from football_kg.models.evidence import Evidence
from football_kg.models.membership import ManagerSpell, RosterMembership
from football_kg.models.relation import Relation
from football_kg.storage.parquet_store import write_table


FIXTURE_URL = "fixture://offline-demo"


def _fixture_evidence(sentence: str, section: str) -> Evidence:
    return Evidence(
        source_url=FIXTURE_URL,
        page_id="fixture-page",
        revision_id="1",
        section=section,
        sentence=sentence,
        retrieved_at="2026-11-02T00:00:00+00:00",
        source_type="fixture",
        source_license="synthetic test fixture; never production",
    )


def run_fixture_demo(
    fixture_path: str | Path = "config/fixtures/offline_demo.json",
    output_dir: str | Path = "outputs/demo",
) -> dict[str, object]:
    fixture_path = Path(fixture_path)
    output_dir = Path(output_dir)
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    entities = [Entity.model_validate(row) for row in payload["entities"]]
    extractor = TextRelationExtractor(entities)

    candidates = []
    evidence: dict[str, Evidence] = {}
    for row in payload["sentences"]:
        relations, items = extractor.extract(
            row["text"], FIXTURE_URL, page_id="fixture-page", revision_id="1", section="Rules"
        )
        candidates.extend(relations)
        for item in items:
            stable_item = item.model_copy(update={"retrieved_at": "2026-11-02T00:00:00+00:00"})
            evidence[stable_item.evidence_id] = stable_item

    roster_evidence = _fixture_evidence(
        "Synthetic senior roster records for temporal inference tests.", "Roster"
    )
    manager_evidence = _fixture_evidence(
        "Synthetic head-coach spell for temporal inference tests.", "Managerial career"
    )
    evidence[roster_evidence.evidence_id] = roster_evidence
    evidence[manager_evidence.evidence_id] = manager_evidence
    memberships = [
        RosterMembership(
            **row,
            source_url=FIXTURE_URL,
            evidence_refs=[roster_evidence.evidence_id],
        )
        for row in payload["memberships"]
    ]
    spells = [
        ManagerSpell(
            **row,
            source_url=FIXTURE_URL,
            evidence_refs=[manager_evidence.evidence_id],
        )
        for row in payload["manager_spells"]
    ]
    candidates.extend(infer_teammates(memberships))
    candidates.extend(infer_coached_players(spells, memberships))
    candidates = [
        Relation.model_validate(
            {**row.model_dump(mode="json"), "created_at": "2026-11-02T00:00:00+00:00"}
        )
        for row in candidates
    ]
    candidates = deduplicate_relations(candidates)
    graph_edges = accepted_relations(candidates)
    evidence_rows = sorted(evidence.values(), key=lambda item: item.evidence_id)
    integrity = validate_graph(entities, graph_edges, evidence_rows)
    if not integrity["valid"]:
        raise ValueError(f"fixture graph failed integrity: {integrity['errors']}")

    output_dir.mkdir(parents=True, exist_ok=True)
    export_graph(entities, graph_edges, evidence_rows, output_dir)
    write_table(candidates, output_dir / "candidates.parquet")
    write_table(candidates, output_dir / "candidates.csv")
    write_table(memberships, output_dir / "roster_memberships.parquet")
    write_table(spells, output_dir / "manager_spells.parquet")

    metrics_dir = output_dir / "metrics"
    metrics_dir.mkdir(parents=True, exist_ok=True)
    relation_rows = relation_summary(candidates, graph_edges)
    write_table(relation_rows, metrics_dir / "relation_summary.csv")
    summary = build_graph_summary(entities, graph_edges)
    summary.update(
        {
            "fixture_only": True,
            "production_data": False,
            "integrity": integrity,
            "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "input_sha256": hashlib.sha256(fixture_path.read_bytes()).hexdigest(),
        }
    )
    (metrics_dir / "graph_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8"
    )
    return summary
