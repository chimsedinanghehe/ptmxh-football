from football_kg.extraction.coach_player_inference import infer_coached_players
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

