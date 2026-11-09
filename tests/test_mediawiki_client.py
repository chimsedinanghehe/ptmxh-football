from football_kg.ingestion.cache import JsonCache
from football_kg.ingestion.mediawiki_client import MediaWikiClient, normalize_properties


def test_normalize_properties_supports_formatversion_two_mapping() -> None:
    assert normalize_properties(
        {"wikibase_item": "Q123", "displaytitle": {"*": "Example"}}
    ) == {"wikibase_item": "Q123", "displaytitle": "Example"}


def test_normalize_properties_supports_legacy_list() -> None:
    assert normalize_properties(
        [{"name": "wikibase_item", "*": "Q123"}, {"name": "empty"}, "invalid"]
    ) == {"wikibase_item": "Q123", "empty": None}


def test_fetch_page_reads_mapping_properties_and_caches(monkeypatch, tmp_path) -> None:
    client = MediaWikiClient(
        user_agent="FootballKGTest/0.1 (test@example.invalid)",
        cache=JsonCache(tmp_path),
        min_delay_seconds=0,
    )
    metadata_payload = {
        "query": {
            "pages": [
                {
                    "title": "Example",
                    "pageid": 123,
                    "fullurl": "https://en.wikipedia.org/wiki/Example",
                    "pageprops": {"wikibase_item": "Q789"},
                    "revisions": [{"revid": 456}],
                }
            ]
        }
    }
    parse_payload = {
        "parse": {
            "title": "Example",
            "pageid": 123,
            "properties": {},
            "text": "<p>Example</p>",
            "wikitext": "Example",
            "sections": [],
            "links": [],
        }
    }
    requests = []

    def fake_request(params):
        requests.append(params["action"])
        return metadata_payload if params["action"] == "query" else parse_payload

    monkeypatch.setattr(client, "_request", fake_request)
    try:
        page = client.fetch_page("Example")
        cached = client.fetch_page("Example")
    finally:
        client.close()
    assert page["wikidata_id"] == "Q789"
    assert page["revision_id"] == "456"
    assert cached["cache_hit"] is True
    assert requests == ["query", "parse"]
