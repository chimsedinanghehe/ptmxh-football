from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
from pydantic import BaseModel, ConfigDict, Field

from football_kg.models.entity import Entity
from football_kg.models.enums import VerificationStatus
from football_kg.models.evidence import Evidence
from football_kg.models.relation import Relation
from football_kg.storage.parquet_store import read_table, write_table


CONTRACT_VERSION = "1.2.0"
SNAPSHOT_TABLES: dict[str, type[BaseModel]] = {
    "nodes.parquet": Entity,
    "edges.parquet": Relation,
    "evidence.parquet": Evidence,
}


class NodeContract(BaseModel):
    """Node columns and Entity schema fingerprint that one contract version was written with."""

    fields: tuple[str, ...]
    schema_sha256: str


# 1.1.0 added the infobox profile columns; 1.2.0 added nationality and league. Older snapshots stay readable so they can be
# re-activated for rollback; they are verified and hashed against their own columns.
LEGACY_NODE_CONTRACTS: dict[str, NodeContract] = {
    "1.0.0": NodeContract(
        fields=(
            "entity_id", "entity_type", "name", "canonical_title", "wikidata_id",
            "wikipedia_url", "aliases", "roles", "first_seen_source", "country",
            "team_level", "verification_status",
        ),
        schema_sha256="478e609abf18cfcb746c28efa9050a2b0593d3ca01ab1d49d529df07a2ecf8fb",
    ),
    "1.1.0": NodeContract(
        fields=(
            "entity_id", "entity_type", "name", "canonical_title", "wikidata_id",
            "wikipedia_url", "aliases", "roles", "first_seen_source", "country",
            "team_level", "verification_status", "full_name", "birth_date", "birth_place",
            "death_date", "death_place", "height_cm", "positions", "nicknames", "founded",
            "ground", "capacity", "profile_page_id", "profile_revision_id",
        ),
        schema_sha256="52f86ff8f625627b7ed1ee8fc9cf1108866dcb3a817811c08986b660a6756185",
    ),
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_hash(
    rows: list[BaseModel], key: str, fields: tuple[str, ...] | None = None
) -> str:
    digest = hashlib.sha256()
    include = set(fields) if fields is not None else None
    for row in sorted(rows, key=lambda item: str(getattr(item, key))):
        payload = json.dumps(
            row.model_dump(mode="json", include=include),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        digest.update(payload.encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def _schema_hash(model: type[BaseModel]) -> str:
    payload = json.dumps(model.model_json_schema(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _node_contract(contract_version: str) -> NodeContract:
    if contract_version == CONTRACT_VERSION:
        return NodeContract(fields=tuple(Entity.model_fields), schema_sha256=_schema_hash(Entity))
    if contract_version in LEGACY_NODE_CONTRACTS:
        return LEGACY_NODE_CONTRACTS[contract_version]
    raise ValueError(f"Contract version không hỗ trợ: {contract_version}")


class SnapshotFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: int = Field(ge=0)
    bytes: int = Field(ge=0)
    sha256: str
    columns: list[str]
    schema_sha256: str


class SnapshotValidation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    duplicate_node_ids: int = 0
    duplicate_edge_ids: int = 0
    duplicate_evidence_ids: int = 0
    orphan_edges: int = 0
    missing_evidence_refs: int = 0
    candidate_nodes_excluded: int = 0
    nonaccepted_edges_excluded: int = 0


class SnapshotManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contract_version: str = CONTRACT_VERSION
    snapshot_id: str
    created_at: str
    accepted_only: bool = True
    row_counts: dict[str, int]
    content_hashes: dict[str, str]
    files: dict[str, SnapshotFile]
    source_files: dict[str, str]
    validation: SnapshotValidation


class SnapshotData(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    manifest: SnapshotManifest
    entities: list[Entity]
    relations: list[Relation]
    evidence: list[Evidence]


def _required_paths(directory: Path) -> dict[str, Path]:
    paths = {name: directory / name for name in SNAPSHOT_TABLES}
    missing = [str(path) for path in paths.values() if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Thiếu bảng Parquet bắt buộc: {', '.join(missing)}")
    return paths


def _duplicates(values: list[str]) -> int:
    return len(values) - len(set(values))


def accepted_graph(
    source_dir: str | Path,
) -> tuple[list[Entity], list[Relation], list[Evidence], SnapshotValidation]:
    """Read and validate the strict accepted-only view of processed Parquet data."""
    source_dir = Path(source_dir)
    paths = _required_paths(source_dir)
    all_entities = read_table(paths["nodes.parquet"], Entity)
    all_relations = read_table(paths["edges.parquet"], Relation)
    all_evidence = read_table(paths["evidence.parquet"], Evidence)

    entities = [
        entity
        for entity in all_entities
        if str(entity.verification_status) == VerificationStatus.ACCEPTED.value
    ]
    relations = [
        relation
        for relation in all_relations
        if str(relation.verification_status) == VerificationStatus.ACCEPTED.value
    ]
    node_ids = [entity.entity_id for entity in entities]
    edge_ids = [str(relation.edge_id) for relation in relations]
    evidence_ids = [str(item.evidence_id) for item in all_evidence]
    node_id_set = set(node_ids)
    evidence_by_id = {str(item.evidence_id): item for item in all_evidence}
    orphan_edges = [
        edge
        for edge in relations
        if edge.source_id not in node_id_set or edge.target_id not in node_id_set
    ]
    referenced_ids = {
        evidence_id for edge in relations for evidence_id in edge.evidence_refs
    }
    missing_evidence = referenced_ids - set(evidence_by_id)
    validation = SnapshotValidation(
        duplicate_node_ids=_duplicates(node_ids),
        duplicate_edge_ids=_duplicates(edge_ids),
        duplicate_evidence_ids=_duplicates(evidence_ids),
        orphan_edges=len(orphan_edges),
        missing_evidence_refs=len(missing_evidence),
        candidate_nodes_excluded=len(all_entities) - len(entities),
        nonaccepted_edges_excluded=len(all_relations) - len(relations),
    )
    failures = {
        key: value
        for key, value in validation.model_dump().items()
        if key
        in {
            "duplicate_node_ids",
            "duplicate_edge_ids",
            "duplicate_evidence_ids",
            "orphan_edges",
            "missing_evidence_refs",
        }
        and value
    }
    if failures:
        raise ValueError(f"Accepted graph vi phạm data contract: {failures}")

    evidence = [evidence_by_id[evidence_id] for evidence_id in sorted(referenced_ids)]
    return (
        sorted(entities, key=lambda item: item.entity_id),
        sorted(relations, key=lambda item: str(item.edge_id)),
        evidence,
        validation,
    )


def _snapshot_id(
    entities: list[Entity],
    relations: list[Relation],
    evidence: list[Evidence],
    contract_version: str = CONTRACT_VERSION,
) -> tuple[str, dict[str, str]]:
    content_hashes = {
        "nodes": _canonical_hash(entities, "entity_id", _node_contract(contract_version).fields),
        "edges": _canonical_hash(relations, "edge_id"),
        "evidence": _canonical_hash(evidence, "evidence_id"),
    }
    identity = json.dumps(
        {"contract_version": contract_version, **content_hashes},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16], content_hashes


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def build_snapshot(
    source_dir: str | Path = "data/processed",
    snapshots_dir: str | Path = "data/snapshots",
) -> SnapshotManifest:
    source_dir = Path(source_dir)
    snapshots_dir = Path(snapshots_dir)
    entities, relations, evidence, validation = accepted_graph(source_dir)
    snapshot_id, content_hashes = _snapshot_id(entities, relations, evidence)
    destination = snapshots_dir / snapshot_id
    manifest_path = destination / "manifest.json"
    if manifest_path.is_file():
        manifest = SnapshotManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
        validate_snapshot(destination, verify_hashes=True)
        _write_json(
            snapshots_dir / "latest.json",
            {"snapshot_id": snapshot_id, "path": snapshot_id},
        )
        return manifest

    destination.mkdir(parents=True, exist_ok=False)
    write_table(entities, destination / "nodes.parquet", model=Entity)
    write_table(relations, destination / "edges.parquet", model=Relation)
    write_table(evidence, destination / "evidence.parquet", model=Evidence)

    rows_by_file = {
        "nodes.parquet": len(entities),
        "edges.parquet": len(relations),
        "evidence.parquet": len(evidence),
    }
    files: dict[str, SnapshotFile] = {}
    for name, model in SNAPSHOT_TABLES.items():
        path = destination / name
        files[name] = SnapshotFile(
            rows=rows_by_file[name],
            bytes=path.stat().st_size,
            sha256=_sha256_file(path),
            columns=list(pq.read_schema(path).names),
            schema_sha256=_schema_hash(model),
        )
    source_paths = _required_paths(source_dir)
    manifest = SnapshotManifest(
        snapshot_id=snapshot_id,
        created_at=_utc_now(),
        row_counts={
            "nodes": len(entities),
            "edges": len(relations),
            "evidence": len(evidence),
        },
        content_hashes=content_hashes,
        files=files,
        source_files={name: _sha256_file(path) for name, path in source_paths.items()},
        validation=validation,
    )
    _write_json(manifest_path, manifest.model_dump(mode="json"))
    snapshots_dir.mkdir(parents=True, exist_ok=True)
    _write_json(
        snapshots_dir / "latest.json",
        {"snapshot_id": snapshot_id, "path": snapshot_id},
    )
    return manifest


def resolve_snapshot_dir(path: str | Path = "data/snapshots") -> Path:
    path = Path(path)
    latest_path = path / "latest.json"
    if latest_path.is_file():
        latest = json.loads(latest_path.read_text(encoding="utf-8"))
        snapshot_id = str(latest.get("snapshot_id", "")).strip()
        if not snapshot_id:
            raise ValueError("latest.json thiếu snapshot_id")
        resolved = path / snapshot_id
        if not (resolved / "manifest.json").is_file():
            raise FileNotFoundError(f"Không tìm thấy snapshot {snapshot_id}")
        return resolved
    if (path / "manifest.json").is_file():
        return path
    raise FileNotFoundError(f"Không tìm thấy manifest hoặc latest.json trong {path}")


def validate_snapshot(
    snapshot_dir: str | Path, *, verify_hashes: bool = True
) -> SnapshotData:
    snapshot_dir = resolve_snapshot_dir(snapshot_dir)
    manifest_path = snapshot_dir / "manifest.json"
    manifest = SnapshotManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    node_contract = _node_contract(manifest.contract_version)
    paths = _required_paths(snapshot_dir)
    for name, model in SNAPSHOT_TABLES.items():
        actual_columns = list(pq.read_schema(paths[name]).names)
        if model is Entity:
            expected_columns = list(node_contract.fields)
            expected_schema = node_contract.schema_sha256
        else:
            expected_columns = list(model.model_fields)
            expected_schema = _schema_hash(model)
        if actual_columns != expected_columns:
            raise ValueError(
                f"Schema {name} không hợp lệ: {actual_columns} != {expected_columns}"
            )
        file_manifest = manifest.files[name]
        if file_manifest.schema_sha256 != expected_schema:
            raise ValueError(f"Schema fingerprint không khớp cho {name}")
        if verify_hashes and _sha256_file(paths[name]) != file_manifest.sha256:
            raise ValueError(f"Checksum không khớp cho {name}")

    entities = read_table(paths["nodes.parquet"], Entity)
    relations = read_table(paths["edges.parquet"], Relation)
    evidence = read_table(paths["evidence.parquet"], Evidence)
    if any(
        str(item.verification_status) != VerificationStatus.ACCEPTED.value
        for item in [*entities, *relations]
    ):
        raise ValueError("Snapshot chứa node hoặc edge chưa accepted")
    snapshot_id, hashes = _snapshot_id(entities, relations, evidence, manifest.contract_version)
    if snapshot_id != manifest.snapshot_id or hashes != manifest.content_hashes:
        raise ValueError("snapshot_id không khớp nội dung accepted graph")
    actual_counts = {
        "nodes": len(entities),
        "edges": len(relations),
        "evidence": len(evidence),
    }
    if actual_counts != manifest.row_counts:
        raise ValueError(f"Row counts không khớp manifest: {actual_counts}")
    return SnapshotData(
        manifest=manifest,
        entities=entities,
        relations=relations,
        evidence=evidence,
    )
