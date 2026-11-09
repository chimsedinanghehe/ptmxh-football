import hashlib
from pathlib import Path

from football_kg.demo import run_fixture_demo


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_fixture_pipeline_is_offline_and_idempotent(tmp_path) -> None:
    first = run_fixture_demo(output_dir=tmp_path)
    files = [tmp_path / "nodes.csv", tmp_path / "edges.csv", tmp_path / "evidence.csv"]
    hashes = [digest(path) for path in files]
    second = run_fixture_demo(output_dir=tmp_path)
    assert first["total_nodes"] == second["total_nodes"]
    assert first["total_edges"] == second["total_edges"]
    assert hashes == [digest(path) for path in files]
    assert first["integrity"]["valid"] is True

