import pytest

from football_kg.inspection.article_inspector import (
    inspect_fetched_page,
    wikipedia_title_from_url,
)


def fetched_page(title: str, html: str) -> dict[str, object]:
    return {
        "title": title,
        "page_id": "123",
        "revision_id": "456",
        "wikidata_id": "Q123",
        "url": f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}",
        "html": html,
        "retrieved_at": "2026-11-11T00:00:00+00:00",
        "source_type": "wikipedia",
        "source_license": "CC BY-SA 4.0",
        "cache_hit": False,
    }


def test_wikipedia_title_from_url_decodes_main_namespace_title() -> None:
    assert wikipedia_title_from_url(
        "https://en.wikipedia.org/wiki/Pep_Guardiola"
    ) == "Pep Guardiola"


@pytest.mark.parametrize(
    "url",
    [
        "http://en.wikipedia.org/wiki/Pep_Guardiola",
        "https://vi.wikipedia.org/wiki/Pep_Guardiola",
        "https://en.wikipedia.org/w/index.php?title=Pep_Guardiola",
        "https://en.wikipedia.org/wiki/Category:Football",
    ],
)
def test_wikipedia_title_from_url_rejects_unsupported_urls(url: str) -> None:
    with pytest.raises(ValueError):
        wikipedia_title_from_url(url)


def test_inspector_explains_agent_discovery_and_structured_preview() -> None:
    page = fetched_page(
        "Player Alpha",
        """
        <table class="infobox">
          <tr><th>Date of birth</th><td>1 January 1990</td></tr>
          <tr><th>Senior career</th></tr>
          <tr><td>2018-2020</td><td><a title="Club X">Club X</a></td></tr>
        </table>
        <p>Player Alpha is represented by agent
          <a href="/wiki/Agent_Z" title="Agent Z">Agent Z</a>.
        </p>
        """,
    )

    report = inspect_fetched_page(page)

    assert report["phase"]["number"] == 1
    assert report["classification"] == {
        "entity_type": "Person",
        "roles": ["player"],
        "explanation": "Phân loại từ Infobox, bảng sự nghiệp và mô tả đầu bài.",
    }
    assert report["counts"]["career_rows"] == 1
    discovery = report["discoveries"][0]
    assert discovery["title"] == "Agent Z"
    assert discovery["rule"] == "explicit_agent_link_v1"
    assert report["graph_preview"]["entities"]


def test_inspector_explains_club_manager_and_squad_discovery() -> None:
    page = fetched_page(
        "Club X",
        """
        <table class="infobox">
          <tr><th>Founded</th><td>1900</td></tr>
          <tr><th>Ground</th><td>Example Ground</td></tr>
          <tr><th>Manager</th><td><a href="/wiki/Coach_A" title="Coach A">Coach A</a></td></tr>
        </table>
        <table class="football-squad">
          <tr><th>No.</th><th>Player</th></tr>
          <tr><td>9</td><td><a href="/wiki/Player_B" title="Player B">Player B</a></td></tr>
        </table>
        <p>Club X is a football club.</p>
        """,
    )

    report = inspect_fetched_page(page)

    assert report["classification"]["entity_type"] == "Club"
    assert {(row["title"], row["role"]) for row in report["discoveries"]} == {
        ("Coach A", "coach"),
        ("Player B", "player"),
    }
    assert {row["rule"] for row in report["discoveries"]} == {
        "club_current_coach_v1",
        "club_current_player_v1",
    }
