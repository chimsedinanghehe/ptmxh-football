import json

from football_kg.ingestion.crawler import crawl_titles


def test_crawler_indexes_links_when_page_is_saved(tmp_path) -> None:
    class FakeClient:
        def fetch_page(self, title: str, force_refresh: bool = False) -> dict[str, object]:
            assert force_refresh is False
            return {
                "title": title,
                "page_id": "1",
                "revision_id": "10",
                "html": (
                    '<p>Player Alpha is represented by agent '
                    '<a title="Agent Z">Agent Z</a>.</p>'
                ),
                "cache_hit": False,
            }

    summary = crawl_titles(["Player Alpha"], FakeClient(), tmp_path)  # type: ignore[arg-type]
    index = json.loads((tmp_path / "discovered_links.json").read_text(encoding="utf-8"))

    assert summary["succeeded"] == 1
    assert summary["new_pages"] == 1
    assert index["pages"]["Player Alpha"]["revision_id"] == "10"
    assert index["pages"]["Player Alpha"]["outbound_agent_links"][0]["title"] == "Agent Z"
    assert "outbound_club_links" in index["pages"]["Player Alpha"]
    assert "outbound_people_links" in index["pages"]["Player Alpha"]
