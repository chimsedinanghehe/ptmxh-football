from football_kg.ingestion.seed_discovery import (
    discover_candidate_relation_endpoints,
    discover_agents_from_pages,
    discover_club_candidates,
    discover_club_people_candidates,
    discover_club_season_pages,
    discover_from_seasons,
    discover_mixed_titles,
    discover_people_from_clubs,
    discover_relation_search_candidates,
    discover_targeted_people_from_pages,
    merge_discovered_titles,
)


def test_candidate_relation_endpoints_are_interleaved_and_exclude_completed() -> None:
    from types import SimpleNamespace

    entities = [
        SimpleNamespace(
            entity_id="u1",
            verification_status="candidate",
            canonical_title="Conflict Person",
            name="Conflict Person",
            wikipedia_url="https://example/u1",
        ),
        SimpleNamespace(
            entity_id="u2",
            verification_status="candidate",
            canonical_title="Tactical Person",
            name="Tactical Person",
            wikipedia_url="https://example/u2",
        ),
        SimpleNamespace(
            entity_id="u3",
            verification_status="candidate",
            canonical_title="Already Crawled",
            name="Already Crawled",
            wikipedia_url="https://example/u3",
        ),
    ]
    relations = [
        SimpleNamespace(
            relation_type="CONFLICTED_WITH",
            verification_status="candidate",
            source_id="u1",
            target_id="known",
        ),
        SimpleNamespace(
            relation_type="TACTICALLY_INFLUENCED_BY",
            verification_status="candidate",
            source_id="u2",
            target_id="known",
        ),
        SimpleNamespace(
            relation_type="CONFLICTED_WITH",
            verification_status="candidate",
            source_id="u3",
            target_id="known",
        ),
    ]

    rows = discover_candidate_relation_endpoints(
        entities,  # type: ignore[arg-type]
        relations,  # type: ignore[arg-type]
        ["CONFLICTED_WITH", "TACTICALLY_INFLUENCED_BY"],
        exclude_titles={"Already Crawled"},
    )

    assert [(row["title"], row["relation_type"]) for row in rows] == [
        ("Conflict Person", "CONFLICTED_WITH"),
        ("Tactical Person", "TACTICALLY_INFLUENCED_BY"),
    ]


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


def test_targeted_discovery_reuses_lightweight_index(tmp_path) -> None:
    class FirstClient:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def fetch_page(self, title: str) -> dict[str, object]:
            self.calls.append(title)
            return {
                "title": title,
                "page_id": "1",
                "revision_id": "10",
                "html": """
                <p>Player Alpha is represented by agent
                  <a title="Agent Z">Agent Z</a>.
                </p>
                <p>He later worked as assistant to
                  <a title="Coach Y">Coach Y</a>.
                </p>
                """,
            }

    class NoFetchClient:
        def fetch_page(self, title: str) -> dict[str, object]:
            raise AssertionError(f"HTML cache was read again for {title}")

    index_path = tmp_path / "discovered_links.json"
    first_client = FirstClient()
    first = discover_targeted_people_from_pages(
        first_client,  # type: ignore[arg-type]
        ["Player Alpha"],
        discovery_index_path=index_path,
    )
    second = discover_targeted_people_from_pages(
        NoFetchClient(),  # type: ignore[arg-type]
        ["Player Alpha"],
        discovery_index_path=index_path,
    )

    assert first_client.calls == ["Player Alpha"]
    assert second == first
    assert [row["title"] for row in first[0]] == ["Agent Z"]
    assert [row["title"] for row in first[1]] == ["Coach Y"]


def test_club_discovery_reuses_lightweight_index(tmp_path) -> None:
    season_html = """
    <h2>Stadiums and locations</h2>
    <table><tr><th>Team</th></tr>
      <tr><td><a href="/wiki/Club_X" title="Club X">Club X</a></td></tr>
    </table>
    """
    club_html = """
    <table class="infobox"><tr><th>Manager</th><td>
      <a href="/wiki/Coach_Y" title="Coach Y">Coach Y</a>
    </td></tr></table>
    <table class="football-squad"><tr><th>Player</th></tr>
      <tr><td><a href="/wiki/Player_Z" title="Player Z">Player Z</a></td></tr>
    </table>
    """

    class FirstClient:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def fetch_page(self, title: str) -> dict[str, object]:
            self.calls.append(title)
            return {
                "title": title,
                "page_id": title,
                "revision_id": "1",
                "url": f"https://en.wikipedia.org/wiki/{title}",
                "html": {"Example season": season_html, "Club X": club_html}[title],
            }

    class NoFetchClient:
        def fetch_page(self, title: str) -> dict[str, object]:
            raise AssertionError(f"HTML cache was read again for {title}")

    seeds = tmp_path / "seeds.yaml"
    seeds.write_text("seasons:\n  - title: Example season\n", encoding="utf-8")
    index_path = tmp_path / "discovered_links.json"
    first_client = FirstClient()

    clubs = discover_from_seasons(
        first_client,  # type: ignore[arg-type]
        seeds,
        discovery_index_path=index_path,
    )
    people = discover_people_from_clubs(
        first_client,  # type: ignore[arg-type]
        ["Club X"],
        discovery_index_path=index_path,
    )
    cached_clubs = discover_from_seasons(
        NoFetchClient(),  # type: ignore[arg-type]
        seeds,
        discovery_index_path=index_path,
    )
    cached_people = discover_people_from_clubs(
        NoFetchClient(),  # type: ignore[arg-type]
        ["Club X"],
        discovery_index_path=index_path,
    )

    assert first_client.calls == ["Example season", "Club X"]
    assert cached_clubs == clubs
    assert cached_people == people
    assert [row["title"] for row in people] == ["Coach Y", "Player Z"]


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


def test_relation_search_discovery_filters_to_selected_relation(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.queries: list[str] = []

        def search_titles(self, query: str, limit: int = 25) -> list[str]:
            self.queries.append(query)
            return [f"Result for {query}"]

    seeds = tmp_path / "seeds.yaml"
    seeds.write_text(
        """
relation_searches:
  - relation_type: TACTICALLY_INFLUENCED_BY
    role: coach
    query: tactical query
  - relation_type: CONFLICTED_WITH
    role: coach
    query: conflict query
""",
        encoding="utf-8",
    )
    client = FakeClient()

    rows = discover_relation_search_candidates(
        client,  # type: ignore[arg-type]
        seeds,
        relation_types=["CONFLICTED_WITH"],
    )

    assert client.queries == ["conflict query"]
    assert [row["relation_type"] for row in rows] == ["CONFLICTED_WITH"]


def test_relation_search_paginates_past_completed_first_page(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.offsets: list[int] = []

        def search_titles(self, query: str, limit: int = 25, offset: int = 0) -> list[str]:
            self.offsets.append(offset)
            if offset == 0:
                return [f"Seen {index}" for index in range(limit)]
            if offset == 25:
                return ["New Conflict One", "New Conflict Two"]
            return []

    seeds = tmp_path / "seeds.yaml"
    seeds.write_text(
        """
relation_search_settings:
  page_size: 25
  max_pages_per_query: 3
  minimum_candidates_per_query: 2
relation_searches:
  - relation_type: CONFLICTED_WITH
    role: coach
    query: conflict query
""",
        encoding="utf-8",
    )
    client = FakeClient()

    rows = discover_relation_search_candidates(
        client,  # type: ignore[arg-type]
        seeds,
        target_candidates=2,
        exclude_titles={f"Seen {index}" for index in range(25)},
    )

    assert client.offsets == [0, 25]
    assert [row["title"] for row in rows] == [
        "New Conflict One",
        "New Conflict Two",
    ]


def test_relation_search_honors_per_query_candidate_goal(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.offsets: list[int] = []

        def search_titles(self, query: str, limit: int = 2, offset: int = 0) -> list[str]:
            self.offsets.append(offset)
            return [f"Coach {offset + index}" for index in range(limit)]

    seeds = tmp_path / "seeds.yaml"
    seeds.write_text(
        """
relation_search_settings:
  page_size: 2
  max_pages_per_query: 4
  minimum_candidates_per_query: 1
relation_searches:
  - relation_type: TACTICALLY_INFLUENCED_BY
    role: coach
    query: deep tactical query
    candidate_goal: 5
""",
        encoding="utf-8",
    )
    client = FakeClient()

    rows = discover_relation_search_candidates(
        client,  # type: ignore[arg-type]
        seeds,
        target_candidates=10,
    )

    assert client.offsets == [0, 2, 4]
    assert len(rows) == 5


def test_relation_search_expands_club_query_templates(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.queries: list[str] = []

        def search_titles(self, query: str, limit: int = 25, offset: int = 0) -> list[str]:
            self.queries.append(query)
            return [f"Result for {query}"]

    seeds = tmp_path / "seeds.yaml"
    seeds.write_text(
        """
relation_search_contexts:
  - Manchester United
  - Barcelona
relation_searches:
  - relation_type: CONFLICTED_WITH
    role: coach
    query: '"{club}" dressing room dispute'
""",
        encoding="utf-8",
    )
    client = FakeClient()

    rows = discover_relation_search_candidates(client, seeds)  # type: ignore[arg-type]

    assert client.queries == [
        '"Manchester United" dressing room dispute',
        '"Barcelona" dressing room dispute',
    ]
    assert len(rows) == 2


def test_priority_relation_batch_is_balanced_and_has_no_generic_fallback(tmp_path) -> None:
    class FakeClient:
        def search_titles(self, query: str, limit: int = 25) -> list[str]:
            return {
                "tactical query": ["Unrelated Topic", "Tactical Search One", "Tactical Search Two"],
                "conflict query": ["Conflict Search One", "Conflict Search Two"],
            }[query]

        def fetch_page(self, title: str) -> dict[str, object]:
            if title == "Unrelated Topic":
                return {"url": title, "html": "<p>This page has no football relationship.</p>"}
            if title.startswith("Tactical Search"):
                return {
                    "url": title,
                    "html": (
                        "<p>He was tactically influenced by "
                        f'<a title="{title} Mentor">{title} Mentor</a>.</p>'
                    ),
                }
            if title.startswith("Conflict Search"):
                return {
                    "url": title,
                    "html": (
                        "<p>After falling out with club manager "
                        f'<a title="{title} Rival">{title} Rival</a>, he left.</p>'
                    ),
                }
            assert title == "Seed Coach"
            return {
                "url": title,
                "html": """
                <p>He was tactically influenced by
                  <a title="Tactical Coach">Tactical Coach</a>.</p>
                <p>After falling out with club manager
                  <a title="Conflict Coach">Conflict Coach</a>, he left.</p>
                """,
            }

    seeds = tmp_path / "seeds.yaml"
    seeds.write_text(
        """
relation_searches:
  - relation_type: TACTICALLY_INFLUENCED_BY
    role: coach
    query: tactical query
  - relation_type: CONFLICTED_WITH
    role: coach
    query: conflict query
""",
        encoding="utf-8",
    )

    titles, counts = discover_mixed_titles(
        FakeClient(),  # type: ignore[arg-type]
        seeds,
        ["Seed Coach"],
        limit=4,
        priority_relations=["TACTICALLY_INFLUENCED_BY", "CONFLICTED_WITH"],
    )

    assert titles == [
        "Tactical Search One",
        "Conflict Search One",
        "Tactical Coach",
        "Conflict Coach",
    ]
    assert counts["priority_relations"] == {
        "TACTICALLY_INFLUENCED_BY": 2,
        "CONFLICTED_WITH": 2,
    }
    assert counts["clubs"] == 0
    assert counts["players"] == 0
    assert counts["pre_screen"] == {
        "checked": 5,
        "accepted": 4,
        "rejected": 1,
        "unavailable": 0,
    }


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
