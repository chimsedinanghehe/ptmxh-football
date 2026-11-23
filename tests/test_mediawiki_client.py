from football_kg.ingestion.cache import JsonCache
from football_kg.ingestion.mediawiki_client import MediaWikiClient, normalize_properties


def test_normalize_properties_supports_formatversion_two_mapping() -> None:
    assert normalize_properties({"wikibase_item": "Q123", "displaytitle": {"*": "Example"}}) == {
        "wikibase_item": "Q123",
        "displaytitle": "Example",
    }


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


def test_search_titles_uses_main_namespace_and_cache(monkeypatch, tmp_path) -> None:
    client = MediaWikiClient(
        user_agent="FootballKGTest/0.1 (test@example.invalid)",
        cache=JsonCache(tmp_path),
        min_delay_seconds=0,
    )
    requests = []

    def fake_request(params):
        requests.append(params)
        return {"query": {"search": [{"title": "Agent One"}, {"title": "Agent Two"}]}}

    monkeypatch.setattr(client, "_request", fake_request)
    try:
        titles = client.search_titles("football agent brokered transfer", limit=12)
        cached = client.search_titles("football agent brokered transfer", limit=12)
    finally:
        client.close()

    assert titles == cached == ["Agent One", "Agent Two"]
    assert len(requests) == 1
    assert requests[0]["srnamespace"] == 0
    assert requests[0]["srlimit"] == 12
    assert requests[0]["sroffset"] == 0


def test_search_titles_caches_each_offset_independently(monkeypatch, tmp_path) -> None:
    client = MediaWikiClient(
        user_agent="FootballKGTest/0.1 (test@example.invalid)",
        cache=JsonCache(tmp_path),
        min_delay_seconds=0,
    )
    requests = []

    def fake_request(params):
        requests.append(params)
        return {"query": {"search": [{"title": f"Result {params['sroffset']}"}]}}

    monkeypatch.setattr(client, "_request", fake_request)
    try:
        first = client.search_titles("conflict query", limit=25, offset=0)
        second = client.search_titles("conflict query", limit=25, offset=25)
        cached_second = client.search_titles("conflict query", limit=25, offset=25)
    finally:
        client.close()

    assert first == ["Result 0"]
    assert second == cached_second == ["Result 25"]
    assert [request["sroffset"] for request in requests] == [0, 25]


def test_filter_human_titles_batches_wikidata_and_caches(monkeypatch, tmp_path) -> None:
    client = MediaWikiClient(
        user_agent="FootballKGTest/0.1 (test@example.invalid)",
        cache=JsonCache(tmp_path),
        min_delay_seconds=0,
    )
    requests = []

    def fake_request(params, api_url=None):
        requests.append((params, api_url))
        if params["action"] == "query":
            return {
                "query": {
                    "pages": [
                        {"title": "Coach One", "pageprops": {"wikibase_item": "Q1"}},
                        {"title": "Progressive rock", "pageprops": {"wikibase_item": "Q2"}},
                    ]
                }
            }
        return {
            "entities": {
                "Q1": {
                    "claims": {
                        "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}],
                        "P106": [{"mainsnak": {"datavalue": {"value": {"id": "Q628099"}}}}],
                    }
                },
                "Q2": {
                    "claims": {"P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q188451"}}}}]}
                },
            }
        }

    monkeypatch.setattr(client, "_request", fake_request)
    try:
        first = client.filter_human_titles(["Coach One", "Progressive rock"])
        cached = client.filter_human_titles(["Coach One", "Progressive rock"])
        football = client.filter_human_titles(
            ["Coach One", "Progressive rock"], require_football_occupation=True
        )
    finally:
        client.close()

    assert first == cached == ["Coach One"]
    assert football == ["Coach One"]
    assert len(requests) == 2
    assert requests[1][1] == "https://www.wikidata.org/w/api.php"
