import hashlib
import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from football_kg.models.entity import Entity
from football_kg.models.evidence import Evidence
from football_kg.models.relation import Relation
from football_kg.snapshot import (
    LEGACY_NODE_CONTRACTS,
    _schema_hash,
    _sha256_file,
    build_snapshot,
    resolve_snapshot_dir,
    validate_snapshot,
)
from football_kg.storage.parquet_store import write_table


def _evidence() -> Evidence:
    return Evidence(
        source_url="https://en.wikipedia.org/wiki/Accepted_Player",
        page_id="10",
        revision_id="20",
        section="Career",
        sentence="Accepted Player played for Accepted Club.",
        retrieved_at="2026-01-01T00:00:00+00:00",
        source_type="wikipedia",
    )


def _write_source(root: Path, *, orphan: bool = False) -> None:
    evidence = _evidence()
    entities = [
        Entity(entity_id="wd:player", entity_type="Person", name="Accepted Player"),
        Entity(entity_id="wd:club", entity_type="Club", name="Accepted Club"),
        Entity(
            entity_id="unresolved:candidate",
            entity_type="Club",
            name="Candidate Club",
            verification_status="candidate",
        ),
    ]
    relations = [
        Relation(
            source_id="wd:player",
            target_id="missing:club" if orphan else "wd:club",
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


def test_build_snapshot_materializes_only_accepted_graph(tmp_path: Path) -> None:
    source = tmp_path / "processed"
    snapshots = tmp_path / "snapshots"
    _write_source(source)

    manifest = build_snapshot(source, snapshots)
    snapshot = validate_snapshot(snapshots)
    repeated = build_snapshot(source, snapshots)

    assert manifest.snapshot_id == repeated.snapshot_id
    assert snapshot.manifest.snapshot_id == manifest.snapshot_id
    assert [entity.entity_id for entity in snapshot.entities] == ["wd:club", "wd:player"]
    assert len(snapshot.relations) == 1
    assert len(snapshot.evidence) == 1
    assert manifest.validation.candidate_nodes_excluded == 1
    assert manifest.accepted_only is True
    assert (snapshots / "latest.json").is_file()


def test_build_snapshot_rejects_accepted_orphan_edge(tmp_path: Path) -> None:
    source = tmp_path / "processed"
    _write_source(source, orphan=True)

    with pytest.raises(ValueError, match="orphan_edges"):
        build_snapshot(source, tmp_path / "snapshots")


def test_validate_snapshot_detects_changed_parquet(tmp_path: Path) -> None:
    source = tmp_path / "processed"
    snapshots = tmp_path / "snapshots"
    _write_source(source)
    manifest = build_snapshot(source, snapshots)
    snapshot_dir = snapshots / manifest.snapshot_id
    write_table(
        [Entity(entity_id="wd:changed", entity_type="Person", name="Changed")],
        snapshot_dir / "nodes.parquet",
        model=Entity,
    )

    with pytest.raises(ValueError, match="Checksum"):
        validate_snapshot(snapshot_dir)


def test_resolve_snapshot_dir_prefers_latest_over_legacy_root_manifest(
    tmp_path: Path,
) -> None:
    snapshots = tmp_path / "snapshots"
    latest_snapshot = snapshots / "new-snapshot"
    latest_snapshot.mkdir(parents=True)
    (snapshots / "manifest.json").write_text("{}", encoding="utf-8")
    (latest_snapshot / "manifest.json").write_text("{}", encoding="utf-8")
    (snapshots / "latest.json").write_text(
        '{"snapshot_id": "new-snapshot"}', encoding="utf-8"
    )

    assert resolve_snapshot_dir(snapshots) == latest_snapshot


def _write_legacy_snapshot(root: Path) -> str:
    """Write a snapshot the way contract 1.0.0 did: 12 node columns, id over those columns."""
    legacy = LEGACY_NODE_CONTRACTS["1.0.0"]
    evidence = _evidence()
    player = Entity(entity_id="wd:player", entity_type="Person", name="Accepted Player")
    node_rows = [{key: player.model_dump(mode="json")[key] for key in legacy.fields}]
    edges: list[Relation] = []
    root.mkdir(parents=True)
    write_table(node_rows, root / "nodes.parquet", columns=legacy.fields)
    write_table(edges, root / "edges.parquet", model=Relation)
    write_table([evidence], root / "evidence.parquet", model=Evidence)

    def digest(rows: list[dict]) -> str:
        lines = "".join(
            json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
            for row in rows
        )
        return hashlib.sha256(lines.encode("utf-8")).hexdigest()

    hashes = {
        "nodes": digest(node_rows),
        "edges": digest([]),
        "evidence": digest([evidence.model_dump(mode="json")]),
    }
    identity = json.dumps({"contract_version": "1.0.0", **hashes}, sort_keys=True, separators=(",", ":"))
    snapshot_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
    schemas = {"nodes.parquet": legacy.schema_sha256, "edges.parquet": _schema_hash(Relation),
               "evidence.parquet": _schema_hash(Evidence)}
    manifest = {
        "contract_version": "1.0.0",
        "snapshot_id": snapshot_id,
        "created_at": "2026-11-23T00:00:00+00:00",
        "row_counts": {"nodes": 1, "edges": 0, "evidence": 1},
        "content_hashes": hashes,
        "files": {
            name: {
                "rows": {"nodes.parquet": 1, "edges.parquet": 0, "evidence.parquet": 1}[name],
                "bytes": (root / name).stat().st_size,
                "sha256": _sha256_file(root / name),
                "columns": list(pq.read_schema(root / name).names),
                "schema_sha256": schemas[name],
            }
            for name in schemas
        },
        "source_files": {},
        "validation": {},
    }
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return snapshot_id


def test_legacy_1_0_0_snapshot_still_validates_with_its_id(tmp_path: Path) -> None:
    snapshot_id = _write_legacy_snapshot(tmp_path / "legacy")

    snapshot = validate_snapshot(tmp_path / "legacy")

    assert snapshot.manifest.snapshot_id == snapshot_id
    assert snapshot.manifest.contract_version == "1.0.0"
    assert snapshot.entities[0].birth_date is None


def test_current_snapshot_round_trips_profile_fields(tmp_path: Path) -> None:
    source = tmp_path / "processed"
    _write_source(source)
    club = Entity(
        entity_id="wd:club", entity_type="Club", name="Accepted Club",
        nicknames=["The Terras"], founded="1890-08-26", capacity=6669,
        profile_page_id="1004884", profile_revision_id="99",
    )
    player = Entity(entity_id="wd:player", entity_type="Person", name="Accepted Player")
    write_table([player, club], source / "nodes.parquet", model=Entity)

    manifest = build_snapshot(source, tmp_path / "snapshots")
    snapshot = validate_snapshot(tmp_path / "snapshots")

    assert manifest.contract_version == "1.1.0"
    loaded = {entity.entity_id: entity for entity in snapshot.entities}
    assert loaded["wd:club"] == club


def test_unknown_contract_version_is_rejected(tmp_path: Path) -> None:
    _write_legacy_snapshot(tmp_path / "legacy")
    manifest_path = tmp_path / "legacy" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["contract_version"] = "0.9.0"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="Contract version"):
        validate_snapshot(tmp_path / "legacy")
