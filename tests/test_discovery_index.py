import json

from football_kg.ingestion.discovery_index import (
    read_discovery_index,
    upsert_discovery_page,
)


def _page(revision: str, agent: str) -> dict[str, object]:
    return {
        "title": "Player Alpha",
        "page_id": "1",
        "revision_id": revision,
        "html": (
            f'<p>Player Alpha is represented by agent <a title="{agent}">{agent}</a>.</p>'
        ),
    }


def test_discovery_index_is_small_and_revision_is_replaced(tmp_path) -> None:
    path = tmp_path / "discovered_links.json"

    upsert_discovery_page(path, "Player Alpha", _page("10", "Agent One"))
    upsert_discovery_page(path, "Player Alpha", _page("11", "Agent Two"))

    payload = read_discovery_index(path)
    entry = payload["pages"]["Player Alpha"]
    assert entry["revision_id"] == "11"
    assert [row["title"] for row in entry["outbound_agent_links"]] == ["Agent Two"]
    assert "html" not in json.dumps(payload)
