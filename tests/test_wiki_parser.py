from football_kg.preprocessing.infobox_parser import infer_entity_type, parse_career_tables
from football_kg.preprocessing.wiki_parser import parse_sections


HTML = """
<table class="infobox">
  <tr><th colspan="2">Senior career*</th></tr>
  <tr><th>2015–2017</th><td><a title="Club Á">Club Á</a></td><td>20</td></tr>
  <tr><th>2017–2018</th><td><a title="Club B">Club B</a> (loan)</td><td>10</td></tr>
  <tr><th colspan="2">International career</th></tr>
  <tr><th colspan="2">Managerial career</th></tr>
  <tr><th>2020–2022</th><td><a title="Club C">Club C</a></td></tr>
</table>
<p>Lead text [1] with evidence.</p>
<h2>Career</h2><p>He worked at the club.</p>
"""


def test_infobox_parser_distinguishes_loan_and_managerial_rows() -> None:
    parsed = parse_career_tables(HTML)
    assert parsed["senior_career"][0]["club"] == "Club Á"
    assert parsed["senior_career"][1]["is_loan"] is True
    assert parsed["managerial_career"][0]["start_year"] == 2020


def test_section_parser_preserves_evidence_text() -> None:
    sections = parse_sections(HTML)
    assert sections[0].heading == "Lead"
    assert "[1]" not in sections[0].paragraphs[0]
    assert sections[-1].heading == "Career"


def test_entity_type_inference_recognizes_club_infobox() -> None:
    html = """
    <table class="infobox">
      <tr><th>Example FC</th></tr>
      <tr><th>Founded</th><td>1900</td></tr>
      <tr><th>Ground</th><td>Example Stadium</td></tr>
      <tr><th>League</th><td>Example League</td></tr>
    </table>
    """

    assert infer_entity_type(html) == "Club"


def test_entity_type_inference_recognizes_person_without_career_rows() -> None:
    html = """
    <table class="infobox">
      <tr><th>Example Person</th></tr>
      <tr><th>Date of birth</th><td>1 January 2000</td></tr>
      <tr><th>Position(s)</th><td>Midfielder</td></tr>
    </table>
    """

    assert infer_entity_type(html) == "Person"


def test_infobox_parser_keeps_the_current_club_row() -> None:
    html = """
    <table class="infobox">
      <tr><th colspan="2">Senior career*</th></tr>
      <tr><th>2021</th><td><a title="Arsenal F.C.">Arsenal</a> (loan)</td><td>14</td></tr>
      <tr><th>2021–</th><td><a title="Arsenal F.C.">Arsenal</a></td><td>150</td></tr>
    </table>
    """

    rows = parse_career_tables(html)["senior_career"]

    assert [(row["years"], row["is_loan"], row["end_year"]) for row in rows] == [
        ("2021", True, 2022),
        ("2021–", False, None),
    ]
