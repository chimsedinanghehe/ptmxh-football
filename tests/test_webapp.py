from pathlib import Path

import pytest

from football_kg.console import (
    build_commands,
    build_neo4j_import_commands,
    discovered_pages,
    list_outputs,
    pipeline_status,
)


def test_pipeline_status_detects_completed_stages(tmp_path: Path) -> None:
    raw = tmp_path / "data/raw/wikipedia"
    raw.mkdir(parents=True)
    (raw / "page.json").write_text("{}", encoding="utf-8")
    interim = tmp_path / "data/interim"
    interim.mkdir(parents=True)
    (interim / "pages.jsonl").write_text("{}\n", encoding="utf-8")

    states = {item["key"]: item["done"] for item in pipeline_status(tmp_path)}

    assert states["crawl"] is True
    assert states["preprocess"] is True
    assert states["structured"] is False


def test_pipeline_status_marks_old_outputs_stale_after_crawl(tmp_path: Path) -> None:
    files = (
        "data/raw/wikipedia/page.json",
        "data/interim/pages.jsonl",
        "data/interim/nodes.parquet",
        "data/interim/evidence.parquet",
        "data/interim/structured_candidates.parquet",
    )
    for relative in files:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    batch = tmp_path / "outputs/metrics/crawl_batch.json"
    batch.parent.mkdir(parents=True)
    batch.write_text('{"status":"awaiting_processing"}', encoding="utf-8")

    states = {item["key"]: item["done"] for item in pipeline_status(tmp_path)}

    assert states["crawl"] is True
    assert states["preprocess"] is False
    assert states["structured"] is False


def test_build_remaining_starts_at_first_incomplete_step(tmp_path: Path) -> None:
    raw = tmp_path / "data/raw/wikipedia"
    raw.mkdir(parents=True)
    (raw / "page.json").write_text("{}", encoding="utf-8")

    commands = build_commands("remaining", limit=5, root=tmp_path)

    assert commands[0]["key"] == "preprocess"
    assert all(item["key"] != "crawl" for item in commands)


def test_build_single_crawl_step_applies_limit(tmp_path: Path) -> None:
    commands = build_commands("step", limit=7, step="crawl", root=tmp_path)

    assert len(commands) == 1
    assert "--resume" in commands[0]["command"]
    assert "--auto-discover" in commands[0]["command"]
    assert commands[0]["command"][-2:] == ["--limit", "7"]


def test_build_crawl_mode_only_downloads_pages_and_accepts_1000(tmp_path: Path) -> None:
    commands = build_commands("crawl", limit=1000, root=tmp_path)

    assert [item["key"] for item in commands] == ["crawl"]
    assert commands[0]["command"][-2:] == ["--limit", "1000"]


def test_build_crawl_step_adds_selected_priority_relations(tmp_path: Path) -> None:
    commands = build_commands(
        "step",
        limit=7,
        step="crawl",
        root=tmp_path,
        priority_relations=["TACTICALLY_INFLUENCED_BY", "CONFLICTED_WITH"],
    )

    command = commands[0]["command"]
    assert command.count("--priority-relation") == 2
    assert command[command.index("--priority-relation") + 1] == "TACTICALLY_INFLUENCED_BY"
    assert "CONFLICTED_WITH" in command
    assert command[-2:] == ["--limit", "7"]


def test_build_remaining_discovers_next_batch_when_pipeline_is_complete(tmp_path: Path) -> None:
    files = (
        "data/raw/wikipedia/page.json",
        "data/interim/pages.jsonl",
        "data/interim/nodes.parquet",
        "data/interim/evidence.parquet",
        "data/interim/structured_candidates.parquet",
        "data/interim/text_candidates.parquet",
        "data/interim/text_evidence.parquet",
        "data/interim/inferred_candidates.parquet",
        "data/processed/nodes.parquet",
        "data/processed/edges.parquet",
        "data/processed/evidence.parquet",
        "data/processed/candidates.parquet",
        "data/processed/nodes.csv",
        "data/processed/edges.csv",
        "data/processed/evidence.csv",
        "outputs/metrics/graph_summary.json",
        "outputs/metrics/relation_summary.csv",
    )
    for relative in files:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()

    commands = build_commands("remaining", limit=20, root=tmp_path)

    assert commands[0]["key"] == "crawl"
    assert "--resume" in commands[0]["command"]
    assert commands[-1]["key"] == "analyze"


def test_build_full_pipeline_restarts_crawl_without_checkpoint(tmp_path: Path) -> None:
    commands = build_commands("full", limit=20, root=tmp_path)

    crawl = commands[0]["command"]
    assert "--no-resume" in crawl
    assert "--resume" not in crawl
    assert "--auto-discover" in crawl
    assert crawl[-2:] == ["--limit", "20"]


def test_build_reprocess_uses_snapshot_without_crawling(tmp_path: Path) -> None:
    checkpoint = tmp_path / "data/raw/wikipedia/checkpoint.json"
    checkpoint.parent.mkdir(parents=True)
    checkpoint.write_text('{"completed": []}', encoding="utf-8")

    commands = build_commands("reprocess", limit=20, root=tmp_path)

    assert commands[0]["key"] == "preprocess"
    assert commands[-1]["key"] == "analyze"
    assert all(command["key"] != "crawl" for command in commands)


def test_build_process_mode_runs_only_downstream_steps(tmp_path: Path) -> None:
    checkpoint = tmp_path / "data/raw/wikipedia/checkpoint.json"
    checkpoint.parent.mkdir(parents=True)
    checkpoint.write_text('{"completed": []}', encoding="utf-8")

    commands = build_commands("process", limit=1000, root=tmp_path)

    assert commands[0]["key"] == "preprocess"
    assert commands[-1]["key"] == "analyze"
    assert all(command["key"] != "crawl" for command in commands)


@pytest.mark.parametrize("limit", [0, 1001])
def test_build_commands_rejects_invalid_limit(tmp_path: Path, limit: int) -> None:
    with pytest.raises(ValueError):
        build_commands("full", limit=limit, root=tmp_path)


def test_list_outputs_only_returns_supported_artifacts(tmp_path: Path) -> None:
    metrics = tmp_path / "outputs/metrics"
    metrics.mkdir(parents=True)
    (metrics / "summary.json").write_text("{}", encoding="utf-8")
    (metrics / "notes.txt").write_text("private", encoding="utf-8")

    outputs = list_outputs(tmp_path)

    assert [item["name"] for item in outputs] == ["summary.json"]


def test_discovered_pages_reads_only_active_checkpoint_files(tmp_path: Path) -> None:
    raw = tmp_path / "data/raw/wikipedia"
    raw.mkdir(parents=True)
    (raw / "active.json").write_text(
        '{"title":"Active Player","page_id":"1","revision_id":"2"}',
        encoding="utf-8",
    )
    (raw / "stale.json").write_text('{"title":"Stale Player"}', encoding="utf-8")
    (raw / "checkpoint.json").write_text(
        '{"completed":["Active Player"],"files":["active.json"]}',
        encoding="utf-8",
    )

    assert discovered_pages(tmp_path) == [
        {
            "title": "Active Player",
            "page_id": "1",
            "revision_id": "2",
            "retrieved_at": None,
        }
    ]


def test_build_neo4j_import_requires_processed_graph(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="pipeline"):
        build_neo4j_import_commands(tmp_path)


def test_build_neo4j_import_uses_processed_graph(tmp_path: Path) -> None:
    processed = tmp_path / "data/processed"
    processed.mkdir(parents=True)
    (processed / "nodes.parquet").touch()
    (processed / "edges.parquet").touch()
    (processed / "evidence.parquet").touch()

    commands = build_neo4j_import_commands(tmp_path)

    assert [command["key"] for command in commands] == ["snapshot", "analytics", "neo4j"]
    assert commands[-1]["command"][-5:] == [
        "neo4j",
        "sync",
        "--batch-size",
        "500",
        "--replace",
    ]
