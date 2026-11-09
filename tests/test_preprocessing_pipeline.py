import json

from football_kg.preprocessing.pipeline import preprocess_raw, read_preprocessed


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

    assert summary == {"input_files": 1, "pages_written": 1}
    assert [page["title"] for page in read_preprocessed(output)] == ["New Player"]
