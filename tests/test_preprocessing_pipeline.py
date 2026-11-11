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
