import json

from football_kg.preprocessing.pipeline import (
    PREPROCESS_VERSION,
    iter_preprocessed,
    preprocess_raw,
    read_preprocessed,
)


def test_iter_preprocessed_reads_lazily(tmp_path) -> None:
    output = tmp_path / "pages.jsonl"
    output.write_text('{"title": "First"}\nnot-json\n', encoding="utf-8")

    pages = iter_preprocessed(output)

    assert next(pages)["title"] == "First"
    try:
        next(pages)
    except json.JSONDecodeError:
        pass
    else:
        raise AssertionError("the second JSONL row should only be parsed when requested")


def test_preprocess_uses_current_crawl_manifest(tmp_path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    for filename, title in (("old.json", "Old Club"), ("new.json", "New Player")):
        (raw / filename).write_text(
            json.dumps({"title": title, "html": "<p>Example</p>"}),
            encoding="utf-8",
        )
    (raw / "checkpoint.json").write_text(
        json.dumps({"completed": ["New Player"], "files": ["new.json"]}),
        encoding="utf-8",
    )
    output = tmp_path / "pages.jsonl"

    summary = preprocess_raw(raw, output)

    assert summary == {
        "input_files": 1,
        "pages_written": 1,
        "cache_hits": 0,
        "cache_misses": 1,
    }
    assert [page["title"] for page in read_preprocessed(output)] == ["New Player"]


def test_preprocess_materializes_football_agent_as_person(tmp_path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "agent.json").write_text(
        json.dumps(
            {
                "title": "Agent Example",
                "page_id": "123",
                "wikidata_id": "Q123",
                "url": "https://en.wikipedia.org/wiki/Agent_Example",
                "html": (
                    '<table class="infobox"><tr><th>Occupation</th>'
                    "<td>Football agent</td></tr></table>"
                    "<p>Agent Example is an English football agent.</p>"
                ),
            }
        ),
        encoding="utf-8",
    )
    output = tmp_path / "pages.jsonl"

    preprocess_raw(raw, output)
    page = read_preprocessed(output)[0]

    assert page["entity_type_hint"] == "Person"
    assert page["person_roles"] == ["agent"]


def test_preprocess_reuses_revision_and_rebuilds_only_when_it_changes(
    tmp_path, monkeypatch
) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    raw_path = raw / "player.json"
    raw_page = {
        "title": "Cached Player",
        "page_id": 123,
        "revision_id": 456,
        "html": "<p>Cached Player is a footballer.</p>",
    }
    raw_path.write_text(json.dumps(raw_page), encoding="utf-8")
    output = tmp_path / "pages.jsonl"
    first_summary = preprocess_raw(raw, output)
    calls = 0

    def count_call(page: dict[str, object]) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return dict(page)

    monkeypatch.setattr(
        "football_kg.preprocessing.pipeline.preprocess_page",
        count_call,
    )
    cached_summary = preprocess_raw(raw, output)

    raw_page["revision_id"] = 789
    raw_path.write_text(json.dumps(raw_page), encoding="utf-8")
    changed_summary = preprocess_raw(raw, output)

    assert first_summary["cache_misses"] == 1
    assert cached_summary["cache_hits"] == 1
    assert calls == 1
    assert changed_summary["cache_misses"] == 1
    assert read_preprocessed(output)[0]["revision_id"] == 789


def test_preprocess_rebuilds_legacy_snapshot_after_parser_version_change(
    tmp_path, monkeypatch
) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    raw_page = {
        "title": "Legacy Cached Player",
        "page_id": 123,
        "revision_id": 456,
        "html": "<p>Raw content.</p>",
    }
    (raw / "player.json").write_text(json.dumps(raw_page), encoding="utf-8")
    output = tmp_path / "pages.jsonl"
    output.write_text(
        json.dumps({**raw_page, "sections": []}) + "\n",
        encoding="utf-8",
    )

    calls = 0

    def count_call(page):
        nonlocal calls
        calls += 1
        return dict(page)

    monkeypatch.setattr(
        "football_kg.preprocessing.pipeline.preprocess_page",
        count_call,
    )
    summary = preprocess_raw(raw, output)

    assert summary["cache_misses"] == 1
    assert calls == 1
    assert read_preprocessed(output)[0]["_preprocess_version"] == PREPROCESS_VERSION
