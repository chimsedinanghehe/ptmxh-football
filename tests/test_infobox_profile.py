import pytest
from bs4 import BeautifulSoup
from pydantic import ValidationError

from football_kg.extraction.resolver import entity_from_page
from football_kg.models.entity import Entity
from football_kg.preprocessing.infobox_parser import parse_infobox_profile


def _infobox(*rows: str) -> BeautifulSoup:
    return BeautifulSoup(f'<table class="infobox"><tbody>{"".join(rows)}</tbody></table>', "html.parser")


def _row(label: str, cell: str) -> str:
    return f'<tr><th class="infobox-label">{label}</th><td class="infobox-data">{cell}</td></tr>'


CITE = '<sup class="reference"><a href="#cite_note-1">[1]</a></sup>'

# Rows below are trimmed from cached en.wikipedia pages (title, revision in the test name).


def test_person_profile_xabi_alonso_rev_1384510117():
    soup = _infobox(
        _row("Full name", f"Xabier Alonso Olano{CITE}"),
        _row(
            "Date of birth",
            '<span style="display:none">(<span class="bday">1981-11-25</span>)</span>'
            f"25 November 1981 (age 45){CITE}",
        ),
        _row("Place of birth", f'<a href="/wiki/Tolosa,_Spain">Tolosa</a>, Spain{CITE}'),
        _row("Height", f"1.83 m (6 ft 0 in){CITE}"),
        _row("Position", '<a href="/wiki/Midfielder">Midfielder</a>'),
        _row("Current team", "Chelsea (manager)"),
    )
    assert parse_infobox_profile(soup, "Person") == {
        "full_name": "Xabier Alonso Olano",
        "birth_date": "1981-11-25",
        "birth_place": "Tolosa, Spain",
        "height_cm": 183,
        "positions": ["Midfielder"],
    }


def test_death_date_keeps_month_precision_jim_irvine_rev_1383142017():
    soup = _infobox(
        _row("Date of death", 'May 2026<span style="display:none">(2026-05-00)</span> (aged 85)')
    )
    assert parse_infobox_profile(soup, "Person") == {"death_date": "2026-05"}


def test_positions_from_plainlist_rivaldo():
    soup = _infobox(
        _row(
            "Positions",
            '<div class="plainlist"><ul><li>Attacking midfielder</li>'
            "<li>left winger</li><li>forward</li></ul></div>",
        )
    )
    assert parse_infobox_profile(soup, "Person")["positions"] == [
        "Attacking midfielder",
        "left winger",
        "forward",
    ]


def test_height_given_only_in_feet():
    soup = _infobox(_row("Height", "6 ft 7 in"))
    assert parse_infobox_profile(soup, "Person") == {"height_cm": 201}


def test_approximate_birth_year_is_not_recorded():
    soup = _infobox(_row("Date of birth", "c. 1890"))
    assert parse_infobox_profile(soup, "Person") == {}


def test_club_profile_stade_rennais_rev_1382144991():
    soup = _infobox(
        _row("Full name", "Stade Rennais Football Club"),
        _row(
            "Nicknames",
            f"<i>Les Rennais</i> (The Rennais)<br/><i>Les Rouge et Noirs</i> (The Red and Blacks){CITE}",
        ),
        _row(
            "Founded",
            '10 March 1901<span class="noprint">; 125 years ago</span>'
            '<span style="display:none"> (<span class="bday dtstart published updated">1901-03-10</span>)</span>',
        ),
        _row("Stadium", '<a href="/wiki/Roazhon_Park">Roazhon Park</a>'),
        _row("Capacity", f"29,778{CITE}"),
        _row("League", "Ligue 1"),
    )
    assert parse_infobox_profile(soup, "Club") == {
        "full_name": "Stade Rennais Football Club",
        "nicknames": ["Les Rennais (The Rennais)", "Les Rouge et Noirs (The Red and Blacks)"],
        "founded": "1901-03-10",
        "ground": "Roazhon Park",
        "capacity": 29778,
    }


def test_capacity_takes_stated_total_weymouth():
    soup = _infobox(_row("Capacity", "6,669 (969 seated)"))
    assert parse_infobox_profile(soup, "Club") == {"capacity": 6669}


def test_refounded_club_keeps_earliest_founding_pierikos():
    soup = _infobox(
        _row("Founded", "1928<span class=\"noprint\">; 98 years ago</span>, as Megas Alexandros Katerini<hr/>"
             '11 April 1961<span style="display:none"> (<span class="bday">1961-04-11</span>)</span>, as S.F.K. Pierikos')
    )
    assert parse_infobox_profile(soup, "Club") == {"founded": "1928"}


def test_rows_of_nested_tables_are_ignored():
    soup = BeautifulSoup(
        '<table class="infobox"><tr><td><table>'
        '<tr><th>Founded</th><td>1999</td></tr></table></td></tr>'
        '<tr><th>Founded</th><td>1901</td></tr></table>',
        "html.parser",
    )
    assert parse_infobox_profile(soup, "Club") == {"founded": "1901"}


def test_entity_from_page_carries_profile_and_its_revision():
    page = {
        "title": "Stade Rennais FC",
        "page_id": "1004187",
        "revision_id": "1382144991",
        "wikidata_id": "Q19509",
        "url": "https://en.wikipedia.org/wiki/Stade_Rennais_FC",
        "entity_type_hint": "Club",
        "profile": {"founded": "1901-03-10", "capacity": 29778},
    }
    entity = entity_from_page(page, "Club", ["club"])
    assert (entity.founded, entity.capacity) == ("1901-03-10", 29778)
    assert (entity.profile_page_id, entity.profile_revision_id) == ("1004187", "1382144991")


def test_page_without_profile_leaves_provenance_empty():
    page = {"title": "X", "page_id": "1", "revision_id": "2", "url": "u", "profile": {}}
    entity = entity_from_page(page, "Club", ["club"])
    assert entity.profile_revision_id is None and not entity.has_profile()


@pytest.mark.parametrize(
    "fields",
    [
        {"entity_type": "Club", "birth_date": "1901", "profile_revision_id": "1"},
        {"entity_type": "Person", "capacity": 100, "profile_revision_id": "1"},
        {"entity_type": "Person", "birth_date": "1981-11-25"},
        {"entity_type": "Person", "birth_date": "25 Nov 1981", "profile_revision_id": "1"},
    ],
)
def test_entity_rejects_inconsistent_profiles(fields):
    with pytest.raises(ValidationError):
        Entity(entity_id="wd:Q1", name="X", **fields)


@pytest.mark.parametrize(
    ("cell", "expected"),
    [("7.386", 7386), ("30 000", 30000), ("30 000", 30000), ("6,669 (969 seated)", 6669)],
)
def test_capacity_reads_every_thousands_separator_lucchese_hammarby(cell, expected):
    assert parse_infobox_profile(_infobox(_row("Capacity", cell)), "Club") == {"capacity": expected}


def test_two_grounds_with_their_own_capacities_give_neither_value_nycfc():
    soup = _infobox(
        _row("Stadium", "Yankee Stadium<br/>The Bronx, New York<br/>Citi Field<br/>Queens, New York"),
        _row("Capacity", "Yankee Stadium: 28,743<br/>(expandable to 47,422)<br/>Citi Field: 41,922"),
    )
    assert parse_infobox_profile(soup, "Club") == {}


def test_ground_is_the_first_line_without_its_town_lucchese():
    soup = _infobox(_row("Ground", "Stadio Porta Elisa,<br/>Lucca, Italy"))
    assert parse_infobox_profile(soup, "Club") == {"ground": "Stadio Porta Elisa"}


@pytest.mark.parametrize(
    "page_update",
    [{"entity_type_hint": "Club"}, {"revision_id": None}],
    ids=["profile parsed for another type", "no revision to cite"],
)
def test_entity_from_page_drops_a_profile_it_cannot_attribute(page_update):
    page = {
        "title": "Some Person", "page_id": "1", "revision_id": "2", "url": "u",
        "entity_type_hint": "Person", "profile": {"capacity": 12000},
        **page_update,
    }
    entity = entity_from_page(page, "Person", ["player"])
    assert not entity.has_profile() and entity.profile_revision_id is None


@pytest.mark.parametrize(
    "cell",
    [
        "Outdoor:<br/>Soldier Field<br/>Comiskey Park<br/>Wrigley Field",
        "List<br/>Cotton Bowl<br/>Capacity: 70,000<br/>Turnpike Stadium",
        "Murdock Stadium (1975–76)<br/>Rose Bowl (1978–80)",
    ],
    ids=["Chicago Sting", "Dallas Tornado", "Los Angeles Aztecs"],
)
def test_cell_listing_several_grounds_names_none(cell):
    assert parse_infobox_profile(_infobox(_row("Stadium", cell)), "Club") == {}


def test_ground_with_town_and_country_lines_keeps_the_name_salgueiros():
    soup = _infobox(_row("Ground", "Complexo Desportivo de Campanhã<br/>Porto,<br/>Portugal"))
    assert parse_infobox_profile(soup, "Club") == {"ground": "Complexo Desportivo de Campanhã"}


def test_two_line_cell_naming_a_second_ground_names_none_chippa_united():
    soup = _infobox(_row("Ground", "Buffalo City Stadium (night games)<br/>Nelson Mandela Bay Stadium"))
    assert parse_infobox_profile(soup, "Club") == {}


def test_note_line_under_the_ground_keeps_the_name_ifk_norrkoping():
    soup = _infobox(
        _row("Ground", "Idrottsparken, Norrköping<br/>(Formerly known as Platinumcars Arena)")
    )
    assert parse_infobox_profile(soup, "Club") == {"ground": "Idrottsparken, Norrköping"}
