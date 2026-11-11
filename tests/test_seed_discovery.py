from football_kg.ingestion.seed_discovery import (
    discover_agents_from_pages,
    discover_club_candidates,
    discover_club_people_candidates,
    discover_club_season_pages,
    discover_mixed_titles,
    discover_relation_search_candidates,
    discover_targeted_people_from_pages,
    merge_discovered_titles,
)


def test_merge_discovered_titles_deduplicates_and_respects_limit() -> None:
    configured = ["Pep Guardiola", "Manchester City F.C."]
    candidates = [
        {"title": "Manchester City F.C."},
        {"title": "Arsenal F.C."},
        {"title": "Liverpool F.C."},
    ]

    titles = merge_discovered_titles(configured, candidates, limit=3)

    assert titles == ["Pep Guardiola", "Manchester City F.C.", "Arsenal F.C."]


def test_merge_discovered_titles_ignores_blank_and_case_duplicates() -> None:
    titles = merge_discovered_titles(
        ["Pep Guardiola"],
        [{"title": "pep guardiola"}, {"title": " "}, {"title": "Chelsea F.C."}],
    )

    assert titles == ["Pep Guardiola", "Chelsea F.C."]


def test_discover_clubs_from_team_column() -> None:
    page = {
        "url": "https://en.wikipedia.org/wiki/Example_season",
        "html": """
        <h2>Stadiums and locations</h2>
        <table>
          <tr><th>Team</th><th>Stadium</th></tr>
          <tr>
            <td><a href="/wiki/Arsenal_F.C." title="Arsenal F.C.">Arsenal</a></td>
            <td><a href="/wiki/Emirates_Stadium">Emirates Stadium</a></td>
          </tr>
          <tr>
            <td><a href="/wiki/Chelsea_F.C." title="Chelsea F.C.">Chelsea</a></td>
            <td><a href="/wiki/Stamford_Bridge_(stadium)">Stamford Bridge</a></td>
          </tr>
        </table>
        """,
    }

    candidates = discover_club_candidates(page)

    assert [item["title"] for item in candidates] == ["Arsenal F.C.", "Chelsea F.C."]


def test_discover_current_manager_and_squad_players_only() -> None:
    page = {
        "url": "https://en.wikipedia.org/wiki/Example_F.C.",
        "html": """
        <table class="infobox">
          <tr><th>Manager</th><td><a href="/wiki/Alex_Coach" title="Alex Coach">Alex</a></td></tr>
        </table>
        <table class="wikitable football-squad nogrid">
          <tr><th>No.</th><th>Pos.</th><th>Nation</th><th>Player</th></tr>
          <tr><td>1</td><td>GK</td><td>ENG</td><td><a href="/wiki/Sam_Keeper" title="Sam Keeper">Sam</a></td></tr>
          <tr><td>9</td><td>FW</td><td>ESP</td><td><a href="/wiki/Pat_Striker" title="Pat Striker">Pat</a></td></tr>
        </table>
        <table class="wikitable sortable">
          <tr><th>Position</th><th>Name</th></tr>
          <tr><td>Owner</td><td><a href="/wiki/Example_Owner" title="Example Owner">Owner</a></td></tr>
        </table>
        """,
    }

    candidates = discover_club_people_candidates(page)

    assert [(item["title"], item["role"]) for item in candidates] == [
        ("Alex Coach", "coach"),
        ("Sam Keeper", "player"),
        ("Pat Striker", "player"),
    ]


def test_mixed_discovery_reserves_capacity_for_people(tmp_path) -> None:
    season_html = """
    <h2>Stadiums and locations</h2>
    <table><tr><th>Team</th></tr>
      <tr><td><a href="/wiki/New_Club" title="New Club">New Club</a></td></tr>
      <tr><td><a href="/wiki/Second_Club" title="Second Club">Second Club</a></td></tr>
    </table>
    """

    def club_html(prefix: str) -> str:
        return f"""
        <table class="infobox"><tr><th>Head coach</th><td>
          <a href="/wiki/{prefix}_Coach" title="{prefix} Coach">Coach</a>
        </td></tr></table>
        <table class="football-squad"><tr><th>No.</th><th>Player</th></tr>
          <tr><td>1</td><td><a href="/wiki/{prefix}_Player" title="{prefix} Player">Player</a></td></tr>
        </table>
        """

    class FakeClient:
        def fetch_page(self, title: str) -> dict[str, object]:
            pages = {
                "Example season": {"url": "season", "html": season_html},
                "Existing Club": {"url": "existing", "html": club_html("Existing")},
                "New Club": {"url": "new", "html": club_html("New")},
                "Second Club": {"url": "second", "html": club_html("Second")},
            }
            return pages[title]

    seeds = tmp_path / "seeds.yaml"
    seeds.write_text("seasons:\n  - title: Example season\n", encoding="utf-8")

    titles, counts = discover_mixed_titles(
        FakeClient(),  # type: ignore[arg-type]
        seeds,
        ["Existing Club"],
        limit=6,
    )

    assert titles == [
        "Existing Club",
        "New Club",
        "Existing Coach",
        "New Coach",
        "Existing Player",
        "New Player",
    ]
    assert counts == {
        "clubs": 1,
        "players": 2,
        "coaches": 2,
        "agents": 0,
        "relation_pages": 0,
    }

    next_titles, next_counts = discover_mixed_titles(
        FakeClient(),  # type: ignore[arg-type]
        seeds,
        ["Existing Club"],
        limit=2,
        exclude_titles=set(titles),
    )

    assert next_titles == ["Second Club", "Second Coach"]
    assert next_counts == {
        "clubs": 1,
        "players": 0,
        "coaches": 1,
        "agents": 0,
        "relation_pages": 0,
    }


def test_discover_agents_from_explicit_biography_link() -> None:
    class FakeClient:
        def fetch_page(self, title: str) -> dict[str, object]:
            return {
                "url": f"https://en.wikipedia.org/wiki/{title}",
                "html": '<p>Player Alpha is represented by agent <a title="Agent Z">Agent Z</a>.</p>',
            }

    candidates = discover_agents_from_pages(
        FakeClient(),  # type: ignore[arg-type]
        ["Player Alpha"],
    )

    assert [(row["title"], row["role"]) for row in candidates] == [("Agent Z", "agent")]


def test_relation_endpoint_discovery_diversifies_broker_sources() -> None:
    class FakeClient:
        def fetch_page(self, title: str) -> dict[str, object]:
            players = {
                "Agent A": ["Player One", "Player Two"],
                "Agent B": ["Player Three"],
            }[title]
            paragraphs = "".join(
                f'<p>Agent brokered <a title="{player}">{player}</a> move to Club.</p>'
                for player in players
            )
            return {"url": title, "html": paragraphs}

    _, related = discover_targeted_people_from_pages(
        FakeClient(),  # type: ignore[arg-type]
        ["Agent A", "Agent B"],
        agent_target=0,
        relation_target=2,
    )

    assert [row["title"] for row in related] == ["Player One", "Player Three"]


def test_relation_search_discovery_interleaves_queries_and_excludes_seen(tmp_path) -> None:
    class FakeClient:
        def search_titles(self, query: str, limit: int = 25) -> list[str]:
            assert limit == 25
            return {
                "assistant query": ["Seen Coach", "Coach One", "Coach Two"],
                "agent query": ["Agent One", "Agent Two"],
            }[query]

    seeds = tmp_path / "seeds.yaml"
    seeds.write_text(
        """
relation_searches:
  - relation_type: ASSISTANT_TO
    role: coach
    query: assistant query
  - relation_type: BROKERED_TRANSFER
    role: agent
    query: agent query
""",
        encoding="utf-8",
    )

    rows = discover_relation_search_candidates(
        FakeClient(),  # type: ignore[arg-type]
        seeds,
        target_candidates=3,
        exclude_titles={"Seen Coach"},
    )

    assert [(row["title"], row["relation_type"], row["role"]) for row in rows] == [
        ("Coach One", "ASSISTANT_TO", "coach"),
        ("Agent One", "BROKERED_TRANSFER", "agent"),
        ("Coach Two", "ASSISTANT_TO", "coach"),
    ]


def test_discover_club_season_pages_round_robin(tmp_path) -> None:
    class FakeClient:
        def fetch_page(self, title: str) -> dict[str, object]:
            return {
                "url": f"https://en.wikipedia.org/wiki/{title}",
                "html": """
                <h2>Stadiums and locations</h2>
                <table><tr><th>Team</th></tr>
                  <tr><td><a href="/wiki/Club_X" title="Club X">Club X</a></td></tr>
                </table>
                """,
            }

    seeds = tmp_path / "seeds.yaml"
    seeds.write_text(
        "seasons:\n  - title: 2020–21 Premier League\n  - title: 2021–22 Premier League\n",
        encoding="utf-8",
    )

    rows = discover_club_season_pages(FakeClient(), seeds)  # type: ignore[arg-type]

    assert [row["title"] for row in rows] == [
        "2020–21 Club X season",
        "2021–22 Club X season",
    ]
