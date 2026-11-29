from pathlib import Path

import pytest

from football_kg.models.entity import Entity
from football_kg.models.evidence import Evidence
from football_kg.models.relation import Relation
from football_kg.snapshot import build_snapshot, resolve_snapshot_dir, validate_snapshot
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
