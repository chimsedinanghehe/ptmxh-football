"""Season-page squad parsing against cached Wikipedia revisions from the audit."""

import json
from pathlib import Path

import pytest

from football_kg.preprocessing.roster_parser import parse_squad_tables
from football_kg.preprocessing.pipeline import preprocess_page


RAW = Path(__file__).resolve().parents[1] / "data/raw/wikipedia"


@pytest.mark.parametrize(
    ("page_id", "season", "included", "excluded"),
    [
        (
            "46656564", "2015/16",
            {"Darren Fletcher", "Victor Anichebe"},
            {"Joleon Lescott"},
        ),
        (
            "50575749", "2016/17",
            {"Jake Livermore", "Boaz Myhill"},
            {"Rickie Lambert", "Rekeem Harper"},
        ),
        (
            "54173781", "2017/18",
            {"Alex Pritchard"},
            {"Mark Hudson (footballer, born 1982)"},
        ),
        (
            "70897473", "2022/23",
            {"Chris Wood (footballer, born 1991)"},
            {"Gaëtan Bong"},
        ),
        (
            "76624049", "2024/25",
            {"Jørgen Strand Larsen"},
            {"Nigel Lonwijk"},
        ),
        (
            "24224187", "2010/11",
            {"Pedro León", "Pablo Sarabia"},
            set(),
        ),
        (
            "67833838", "2021/22",
            {"Jeremy Sarmiento", "Alexis Mac Allister"},
            set(),
        ),
        (
            "64546208", "2020/21",
            {"Chuba Akpom", "Marcus Browne (footballer)"},
            set(),
        ),
    ],
)
def test_only_senior_roster_sections_produce_confirmed_memberships(
    page_id: str, season: str, included: set[str], excluded: set[str]
) -> None:
    path, = RAW.glob(f"{page_id}_*.json")
    page = json.loads(path.read_text(encoding="utf-8"))
    rows = parse_squad_tables(page["html"], season, page["url"])
    names = {row["player_title"] for row in rows}
    assert included <= names
    assert not excluded.intersection(names)


@pytest.mark.parametrize("page_id", ["54141729", "67436930", "60796993"])
def test_season_article_is_roster_evidence_not_a_club(page_id: str) -> None:
    path, = RAW.glob(f"{page_id}_*.json")
    page = preprocess_page(json.loads(path.read_text(encoding="utf-8")))
    assert page["entity_type_hint"] is None
    assert page["club_people"] == []
    assert page["roster_records"]
