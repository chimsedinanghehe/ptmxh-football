from football_kg.extraction.coach_player_inference import infer_coached_players
from football_kg.extraction.structured_relations import extract_temporal_inputs
from football_kg.extraction.teammate_inference import infer_teammates
from football_kg.models.membership import ManagerSpell, RosterMembership


def membership(player: str, season: str) -> RosterMembership:
    return RosterMembership(
        player_id=player,
        club_id="club",
        season_id=season,
        source_url="fixture://roster",
        evidence_refs=[f"ev:{player}:{season}"],
    )


def test_same_confirmed_senior_roster_creates_one_ordered_teammate_edge() -> None:
    rows = infer_teammates([membership("b", "2020/21"), membership("a", "2020/21")])
    assert len(rows) == 1
    assert (rows[0].source_id, rows[0].target_id) == ("a", "b")


def test_different_seasons_do_not_create_teammates() -> None:
    assert infer_teammates([membership("a", "2020/21"), membership("b", "2021/22")]) == []


def test_coach_player_requires_verified_season_overlap() -> None:
    spell = ManagerSpell(
        coach_id="coach",
        club_id="club",
        seasons=["2020/21"],
        source_url="fixture://manager",
        evidence_refs=["ev:manager"],
    )
    rows = infer_coached_players(
        spell and [spell], [membership("a", "2020/21"), membership("b", "2022/23")]
    )
    assert [row.target_id for row in rows] == ["a"]


def test_coach_player_inference_skips_self_loop() -> None:
    spell = ManagerSpell(
        coach_id="coach-player",
        club_id="club",
        seasons=["2020/21"],
        source_url="fixture://manager",
        evidence_refs=["ev:manager"],
    )

    rows = infer_coached_players([spell], [membership("coach-player", "2020/21")])

    assert rows == []


def test_temporal_inputs_are_built_from_wikipedia_tables(entities) -> None:
    pages = [
        {
            "title": "2020–21 Club X season",
            "page_id": "season-page",
            "revision_id": "rev-season",
            "url": "https://en.wikipedia.org/wiki/2020-21_Club_X_season",
            "retrieved_at": "2026-11-11T00:00:00+00:00",
            "source_license": "CC BY-SA 4.0",
            "roster_records": [
                {
                    "player_title": "Player Alpha",
                    "club_title": "Club X",
                    "season_id": "2020/21",
                }
            ],
            "career": {},
        },
        {
            "title": "Coach Beta",
            "page_id": "coach-page",
            "revision_id": "rev-coach",
            "url": "https://en.wikipedia.org/wiki/Coach_Beta",
            "retrieved_at": "2026-11-11T00:00:00+00:00",
            "source_license": "CC BY-SA 4.0",
            "roster_records": [],
            "career": {
                "managerial_career": [
                    {
                        "years": "2020–2021",
                        "start_year": 2020,
                        "end_year": 2021,
                        "club": "Club X",
                        "club_title": "Club X",
                    }
                ]
            },
        },
    ]

    memberships, spells, evidence = extract_temporal_inputs(pages, entities)

    assert len(memberships) == 1
    assert memberships[0].season_id == "2020/21"
    assert len(spells) == 1
    assert spells[0].seasons == ["2020/21"]
    assert len(evidence) == 2
