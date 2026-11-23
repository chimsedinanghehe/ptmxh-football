from pathlib import Path

from fastapi.testclient import TestClient

from football_kg.analysis.batch import run_analytics_batch
from football_kg.api.main import create_app
from football_kg.models.entity import Entity
from football_kg.models.evidence import Evidence
from football_kg.models.relation import Relation
from football_kg.snapshot import build_snapshot
from football_kg.storage.parquet_store import write_table


def _write_graph(root: Path) -> tuple[str, str]:
    entities = [
        Entity(
            entity_id="wd:player",
            entity_type="Person",
            name="Álvaro Player",
            canonical_title="Alvaro Player",
            aliases=["A. Player"],
            roles=["player"],
            wikipedia_url="https://en.wikipedia.org/wiki/Alvaro_Player",
        ),
        Entity(
            entity_id="wd:club",
            entity_type="Club",
            name="Northbridge FC",
            roles=["club"],
            team_level="senior",
            wikipedia_url="https://en.wikipedia.org/wiki/Northbridge_FC",
        ),
        Entity(
            entity_id="wd:coach",
            entity_type="Person",
            name="Mina Coach",
            roles=["coach"],
            wikipedia_url="https://en.wikipedia.org/wiki/Mina_Coach",
        ),
        Entity(
            entity_id="unresolved:hidden",
            entity_type="Club",
            name="Hidden Candidate",
            roles=["club"],
            verification_status="candidate",
        ),
    ]
    evidence = [
        Evidence(
            source_url="https://en.wikipedia.org/wiki/Alvaro_Player",
            page_id="1",
            revision_id="11",
            section="Career",
            sentence="Álvaro Player played for Northbridge FC.",
            retrieved_at="2026-01-01T00:00:00+00:00",
            source_type="wikipedia",
        ),
        Evidence(
            source_url="https://en.wikipedia.org/wiki/Mina_Coach",
            page_id="2",
            revision_id="22",
            section="Management",
            sentence="Mina Coach managed Northbridge FC.",
            retrieved_at="2026-01-01T00:00:00+00:00",
            source_type="wikipedia",
        ),
    ]
    relations = [
        Relation(
            source_id="wd:player",
            target_id="wd:club",
            relation_type="PLAYED_FOR",
            method="infobox",
            confidence_tier="structured_high",
            verification_status="accepted",
            evidence_refs=[str(evidence[0].evidence_id)],
            source_urls=[evidence[0].source_url],
        ),
        Relation(
            source_id="wd:coach",
            target_id="wd:club",
            relation_type="MANAGED_CLUB",
            method="infobox",
            confidence_tier="structured_high",
            verification_status="accepted",
            evidence_refs=[str(evidence[1].evidence_id)],
            source_urls=[evidence[1].source_url],
        ),
    ]
    write_table(entities, root / "nodes.parquet", model=Entity)
    write_table(relations, root / "edges.parquet", model=Relation)
    write_table(evidence, root / "evidence.parquet", model=Evidence)
    return str(relations[0].edge_id), str(relations[1].edge_id)


def test_api_exposes_only_accepted_graph_and_placeholder_analytics(tmp_path: Path) -> None:
    _write_graph(tmp_path)
    with TestClient(create_app(tmp_path)) as client:
        overview = client.get("/api/overview").json()
        search = client.get("/api/search", params={"q": "alvaro"}).json()
        hidden = client.get("/api/search", params={"q": "Hidden"}).json()
        portrait = client.get("/api/nodes/wd:player").json()

    assert overview["nodes"] == 3
    assert overview["edges"] == 2
    assert overview["data_status"]["analytics"]["status"] == "placeholder"
    assert search["results"][0]["entity_id"] == "wd:player"
    assert hidden["results"] == []
    assert portrait["direct_connections"] == 1
    assert portrait["analytics"]["available_metrics"] == []


def test_api_returns_graph_paths_and_edge_evidence(tmp_path: Path) -> None:
    played_for_id, _ = _write_graph(tmp_path)
    with TestClient(create_app(tmp_path)) as client:
        graph = client.get("/api/nodes/wd:club/graph", params={"hops": 1}).json()
        paths = client.get(
            "/api/paths",
            params={
                "source_id": "wd:player",
                "target_id": "wd:coach",
                "max_hops": 3,
                "direction": "both",
            },
        ).json()
        directed = client.get(
            "/api/paths",
            params={
                "source_id": "wd:player",
                "target_id": "wd:coach",
                "max_hops": 3,
                "direction": "outgoing",
            },
        ).json()
        detail = client.get(f"/api/edges/{played_for_id}").json()

    assert len(graph["nodes"]) == 3
    assert len(graph["edges"]) == 2
    assert paths["paths"][0]["hops"] == 2
    assert directed["paths"] == []
    assert detail["evidence"][0]["sentence"].startswith("Álvaro Player")


def test_api_reads_precomputed_snapshot_analytics(tmp_path: Path) -> None:
    processed = tmp_path / "processed"
    snapshots = tmp_path / "snapshots"
    _write_graph(processed)
    manifest = build_snapshot(processed, snapshots)
    run_analytics_batch(snapshots)

    with TestClient(create_app(snapshots)) as client:
        overview = client.get("/api/overview").json()
        portrait = client.get("/api/nodes/wd:player").json()

    assert overview["data_status"]["snapshot_id"] == manifest.snapshot_id
    assert overview["data_status"]["analytics"]["status"] == "ready"
    assert portrait["analytics"]["status"] == "ready"
    assert portrait["analytics"]["pagerank"] > 0
    assert "analytics" not in portrait["data_gaps"]
