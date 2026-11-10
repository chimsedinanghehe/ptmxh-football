import pytest

from football_kg.extraction.text_relations import TextRelationExtractor


@pytest.mark.parametrize(
    ("sentence", "relation", "source", "target", "status"),
    [
        ("Player Alpha played for Club X.", "PLAYED_FOR", "fixture:player-alpha", "fixture:club-x", "accepted"),
        ("Coach Beta was appointed manager of Club X.", "MANAGED_CLUB", "fixture:coach-beta", "fixture:club-x", "accepted"),
        ("Player Alpha joined Club Y on loan.", "LOANED_TO", "fixture:player-alpha", "fixture:club-y", "accepted"),
        ("Player Beta signed for Club Y.", "TRANSFERRED_TO", "fixture:player-beta", "fixture:club-y", "accepted"),
        ("Coach Alpha served as assistant to Coach Beta.", "ASSISTANT_TO", "fixture:coach-alpha", "fixture:coach-beta", "accepted"),
        ("Coach Beta was assisted by Coach Alpha.", "ASSISTANT_TO", "fixture:coach-alpha", "fixture:coach-beta", "accepted"),
        ("Coach Alpha was tactically influenced by Coach Beta.", "TACTICALLY_INFLUENCED_BY", "fixture:coach-alpha", "fixture:coach-beta", "accepted"),
        ("Agent Z brokered Player Alpha's move to Club Y.", "BROKERED_TRANSFER", "fixture:agent-z", "fixture:player-alpha", "accepted"),
        ("Coach Beta clashed with Player Alpha at the football club.", "CONFLICTED_WITH", "fixture:coach-beta", "fixture:player-alpha", "accepted"),
        ("Player Alpha is represented by Agent Z.", "REPRESENTED_BY", "fixture:player-alpha", "fixture:agent-z", "accepted"),
        ("Agent Z represents Player Alpha.", "REPRESENTED_BY", "fixture:player-alpha", "fixture:agent-z", "accepted"),
    ],
)
def test_rule_extraction_direction_and_review_policy(
    entities, sentence: str, relation: str, source: str, target: str, status: str
) -> None:
    rows, evidence = TextRelationExtractor(entities).extract(sentence, "fixture://rules")
    matches = [row for row in rows if str(row.relation_type) == relation]
    assert matches
    assert matches[0].source_id == source
    assert matches[0].target_id == target
    assert str(matches[0].verification_status) == status
    assert evidence and matches[0].evidence_refs == [evidence[0].evidence_id]


def test_loan_does_not_create_transfer(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Player Alpha joined Club Y on loan.", "fixture://rules"
    )
    assert {str(row.relation_type) for row in rows if str(row.verification_status) != "rejected"} == {
        "LOANED_TO"
    }


def test_repeated_same_entity_does_not_create_self_loop(entities) -> None:
    rows, evidence = TextRelationExtractor(entities).extract(
        "Club X was appointed manager of Club X.", "fixture://self-loop"
    )

    assert rows == []
    assert evidence == []


def test_conflict_departure_keeps_club_and_counterpart_context(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Player Alpha left Club X after falling out with Coach Beta.",
        "fixture://conflict-departure",
    )

    relation = next(
        row for row in rows if str(row.relation_type) == "LEFT_CLUB_DUE_TO_CONFLICT"
    )
    assert relation.source_id == "fixture:player-alpha"
    assert relation.target_id == "fixture:club-x"
    assert relation.context_person_id == "fixture:coach-beta"
    assert str(relation.verification_status) == "accepted"


def test_page_subject_pronoun_can_resolve_conflict_departure(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "After falling out with Coach Beta, he was sold by Club X.",
        "fixture://conflict-departure",
        page_title="Player Alpha",
    )

    relation = next(
        row for row in rows if str(row.relation_type) == "LEFT_CLUB_DUE_TO_CONFLICT"
    )
    assert relation.source_id == "fixture:player-alpha"
    assert relation.target_id == "fixture:club-x"
    assert relation.context_person_id == "fixture:coach-beta"


def test_page_subject_remains_source_when_other_coach_precedes_trigger(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "As a coach, Alpha learned from Coach Beta and served as assistant to Coach Beta.",
        "fixture://assistant",
        page_title="Coach Alpha",
    )

    relation = next(row for row in rows if str(row.relation_type) == "ASSISTANT_TO")
    assert relation.source_id == "fixture:coach-alpha"
    assert relation.target_id == "fixture:coach-beta"


def test_conflict_departure_uses_career_club_and_keeps_destination_context(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "In 1994, after falling out with Coach Beta, he was sold to Club Y.",
        "fixture://conflict-departure",
        page_title="Player Alpha",
        career={
            "senior_career": [
                {
                    "start_year": 1992,
                    "end_year": 1995,
                    "club_title": "Club X",
                }
            ]
        },
    )

    relation = next(
        row for row in rows if str(row.relation_type) == "LEFT_CLUB_DUE_TO_CONFLICT"
    )
    assert relation.target_id == "fixture:club-x"
    assert relation.context_club_id == "fixture:club-y"
