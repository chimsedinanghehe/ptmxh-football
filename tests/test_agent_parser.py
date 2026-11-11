from football_kg.preprocessing.agent_parser import (
    parse_agent_mentions,
    parse_relation_person_mentions,
)
from football_kg.preprocessing.infobox_parser import infer_person_roles


def test_agent_parser_separates_representation_from_occupation() -> None:
    html = """
    <p>Player Alpha is represented by agent <a title="Agent Z">Agent Z</a>.</p>
    <p><a title="Agent Y">Agent Y</a>, a football agent, attended the match.</p>
    """

    mentions = {row["title"]: row for row in parse_agent_mentions(html)}

    assert mentions["Agent Z"]["relationship"] == "represented_by"
    assert mentions["Agent Y"]["relationship"] == "occupation"


def test_role_inference_recognizes_explicit_football_agent() -> None:
    html = """
    <table class="infobox"><tr><th>Occupation</th><td>Football agent</td></tr></table>
    <p>Agent Z is an English football agent.</p>
    """

    assert infer_person_roles(html) == ["agent"]


def test_role_inference_skips_empty_paragraph_before_agent_lead() -> None:
    html = """
    <p></p>
    <p>Example is a retired footballer currently working as a sports agent.</p>
    """

    assert infer_person_roles(html) == ["agent"]


def test_relation_person_parser_finds_historical_coach_targets() -> None:
    html = """
    <p>He served as an assistant to <a title="Coach Alpha">Coach Alpha</a>.</p>
    <p>After falling out with club manager <a title="Coach Beta">Coach Beta</a>, he left.</p>
    """

    mentions = parse_relation_person_mentions(html)

    assert [(row["title"], row["relationship"], row["role"]) for row in mentions] == [
        ("Coach Alpha", "assistant", "coach"),
        ("Coach Beta", "conflict", "coach"),
    ]


def test_relation_person_parser_skips_club_between_assistant_and_head_coach() -> None:
    html = """
    <p>He became assistant manager to
    <a title="Example F.C.">Example</a> head coach
    <a title="Coach Alpha">Coach Alpha</a>.</p>
    """

    mentions = parse_relation_person_mentions(html)

    assert [row["title"] for row in mentions] == ["Coach Alpha"]


def test_relation_person_parser_finds_brokered_player_and_agent_client() -> None:
    html = """
    <p>Agent Z brokered <a title="Player Alpha">Player Alpha</a>'s move to Club Y.</p>
    <p>His clients include <a title="Player Beta">Player Beta</a>.</p>
    """

    mentions = parse_relation_person_mentions(html)

    assert [(row["title"], row["relationship"], row["role"]) for row in mentions] == [
        ("Player Alpha", "brokered_transfer", "player"),
        ("Player Beta", "represented_client", "player"),
    ]
