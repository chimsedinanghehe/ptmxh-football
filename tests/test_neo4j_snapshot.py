from pathlib import Path
from typing import Any

from football_kg.analysis.batch import run_analytics_batch
from football_kg.models.entity import Entity
from football_kg.models.evidence import Evidence
from football_kg.models.relation import Relation
from football_kg.snapshot import build_snapshot
from football_kg.storage.neo4j_importer import sync_snapshot
from football_kg.storage.neo4j_queries import Neo4jQueryService
from football_kg.storage.parquet_store import write_table


class FakeResult:
    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self.rows = rows or []

    def consume(self) -> None:
        return None

    def __iter__(self):
        return iter(self.rows)


class FakeSession:
    def __init__(self, handler=None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.handler = handler

    def __enter__(self) -> "FakeSession":
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def run(
        self,
        query: str,
        parameters: dict[str, Any] | None = None,
        **keyword_parameters: Any,
    ) -> FakeResult:
        parameters = {**(parameters or {}), **keyword_parameters}
        self.calls.append((query, parameters))
        rows = self.handler(query, parameters) if self.handler else []
        return FakeResult(rows)


class FakeDriver:
    def __init__(self, handler=None) -> None:
        self.fake_session = FakeSession(handler)

    def session(self, **_: Any) -> FakeSession:
        return self.fake_session


def _write_source(root: Path) -> None:
    evidence = Evidence(
        source_url="https://example.test/player",
        sentence="Player played for Club.",
        retrieved_at="2026-01-01T00:00:00+00:00",
    )
    entities = [
        Entity(entity_id="wd:player", entity_type="Person", name="Player"),
        Entity(entity_id="wd:club", entity_type="Club", name="Club"),
    ]
    relations = [
        Relation(
            source_id="wd:player",
            target_id="wd:club",
            relation_type="PLAYED_FOR",
            method="infobox",
            confidence_tier="structured_high",
            verification_status="accepted",
            evidence_refs=[str(evidence.evidence_id)],
            source_urls=[evidence.source_url],
        )
    ]
    write_table(entities, root / "nodes.parquet", model=Entity)
    write_table(relations, root / "edges.parquet", model=Relation)
    write_table([evidence], root / "evidence.parquet", model=Evidence)


def test_sync_snapshot_imports_metrics_evidence_and_snapshot_metadata(tmp_path: Path) -> None:
    source = tmp_path / "processed"
    snapshots = tmp_path / "snapshots"
    _write_source(source)
    snapshot = build_snapshot(source, snapshots)
    run_analytics_batch(snapshots)
    driver = FakeDriver()

    result = sync_snapshot(driver, snapshots, batch_size=20, replace=True)

    assert result == {
        "snapshot_id": snapshot.snapshot_id,
        "nodes": 2,
        "edges": 1,
        "evidence": 1,
        "analytics_nodes": 2,
    }
    calls = driver.fake_session.calls
    assert any("MERGE (e:Evidence" in query for query, _ in calls)
    assert any("MATCH (e:Entity" in query and "SET e +=" in query for query, _ in calls)
    assert any("MERGE (s:GraphSnapshot" in query for query, _ in calls)
    relation_parameters = next(
        parameters for query, parameters in calls if "MERGE (a)-[r:PLAYED_FOR" in query
    )
    assert relation_parameters["rows"][0]["properties"]["snapshot_id"] == snapshot.snapshot_id


def test_neo4j_query_layer_returns_search_graph_paths_and_evidence() -> None:
    center = {"entity_id": "wd:a", "name": "Alpha"}
    neighbor = {"entity_id": "wd:b", "name": "Beta"}
    edge = {
        "edge_id": "edge:1",
        "source_id": "wd:a",
        "target_id": "wd:b",
        "relation_type": "TEAMMATE_OF",
    }

    def handler(query: str, parameters: dict[str, Any]) -> list[dict[str, Any]]:
        if "queryNodes" in query:
            assert parameters["query"] == "Alpha* AND Player*"
            return [{"entity": center, "score": 1.0}]
        if "OPTIONAL MATCH path" in query:
            return [{"center": center, "nodes": [center, neighbor], "edges": [edge]}]
        if "MATCH path=" in query:
            return [{"hops": 1, "nodes": [center, neighbor], "edges": [edge]}]
        if "OPTIONAL MATCH (item:Evidence)" in query:
            return [{"edge": edge, "evidence": [{"evidence_id": "ev:1"}]}]
        return []

    service = Neo4jQueryService(FakeDriver(handler))

    assert service.search("Alpha Player")[0]["entity"]["entity_id"] == "wd:a"
    graph = service.neighborhood("wd:a", hops=2)
    assert graph is not None
    assert len(graph["nodes"]) == 2
    assert graph["edges"] == [edge]
    assert service.paths("wd:a", "wd:b", direction="outgoing")[0]["hops"] == 1
    assert service.evidence("edge:1")["evidence"][0]["evidence_id"] == "ev:1"
