import json

import spacy

import football_kg.cli as cli
from football_kg.nlp.pipeline import (
    page_doc_cache_path,
    read_page_docs,
    write_page_docs,
)


def test_page_doc_cache_round_trip_and_content_check(tmp_path) -> None:
    nlp = spacy.blank("en")
    nlp.add_pipe("sentencizer")
    page = {"page_id": 123, "revision_id": 456, "_preprocess_version": 1}
    texts = ["First paragraph.", "Second paragraph."]
    path = page_doc_cache_path(tmp_path, page, nlp)

    write_page_docs(path, list(nlp.pipe(texts)))

    cached = read_page_docs(path, nlp, texts)
    assert cached is not None
    assert [doc.text for doc in cached] == texts
    assert read_page_docs(path, nlp, ["Changed paragraph."]) is None


def test_page_doc_cache_path_changes_with_revision_and_preprocess_version(tmp_path) -> None:
    nlp = spacy.blank("en")
    original = page_doc_cache_path(
        tmp_path,
        {"page_id": 123, "revision_id": 456, "_preprocess_version": 1},
        nlp,
    )
    new_revision = page_doc_cache_path(
        tmp_path,
        {"page_id": 123, "revision_id": 789, "_preprocess_version": 1},
        nlp,
    )
    new_preprocess = page_doc_cache_path(
        tmp_path,
        {"page_id": 123, "revision_id": 456, "_preprocess_version": 2},
        nlp,
    )

    assert original != new_revision
    assert original != new_preprocess


def test_extract_text_skips_spacy_for_cached_page(tmp_path, monkeypatch) -> None:
    pages = tmp_path / "pages.jsonl"
    pages.write_text(
        "\n".join(
            json.dumps(page)
            for page in (
            {
                "title": "Cached Page",
                "page_id": 123,
                "revision_id": 456,
                "_preprocess_version": 1,
                "url": "https://example.test/page",
                "career": {},
                "sections": [{"heading": "Lead", "paragraphs": ["One sentence."]}],
            },
            {
                "title": "Second Cached Page",
                "page_id": 789,
                "revision_id": 1011,
                "_preprocess_version": 1,
                "url": "https://example.test/second-page",
                "career": {},
                "sections": [{"heading": "Lead", "paragraphs": ["Two sentence."]}],
            },
            )
        )
        + "\n",
        encoding="utf-8",
    )
    rules = tmp_path / "rules"
    rules.mkdir()
    parsed_by_run: list[list[str]] = []
    batches_by_run: list[list[list[str]]] = []

    class CountingNlp:
        def __init__(self) -> None:
            self.inner = spacy.blank("en")
            self.inner.add_pipe("sentencizer")
            self.vocab = self.inner.vocab
            self.meta = self.inner.meta
            self.lang = self.inner.lang
            self.parsed: list[str] = []
            self.batches: list[list[str]] = []

        def pipe(self, texts, batch_size=64):
            values = list(texts)
            self.parsed.extend(values)
            self.batches.append(values)
            return self.inner.pipe(values, batch_size=batch_size)

    class FakeExtractor:
        def __init__(self, entities, rules_dir) -> None:
            del entities, rules_dir
            self.nlp = CountingNlp()
            parsed_by_run.append(self.nlp.parsed)
            batches_by_run.append(self.nlp.batches)

        def extract(self, *args, **kwargs):
            del args, kwargs
            return [], []

    monkeypatch.setattr(cli, "TextRelationExtractor", FakeExtractor)
    monkeypatch.setattr(cli, "read_table", lambda *args, **kwargs: [])
    monkeypatch.setattr(cli, "write_table", lambda *args, **kwargs: None)
    arguments = {
        "rules": rules,
        "pages": pages,
        "nodes": tmp_path / "nodes.parquet",
        "output": tmp_path / "text_candidates.parquet",
        "cache": tmp_path / "spacy",
    }

    cli.extract_text(**arguments)
    cli.extract_text(**arguments)

    assert parsed_by_run == [["One sentence.", "Two sentence."], []]
    assert batches_by_run == [[["One sentence."], ["Two sentence."]], []]
