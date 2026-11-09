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
        ("Coach Alpha was tactically influenced by Coach Beta.", "TACTICALLY_INFLUENCED_BY", "fixture:coach-alpha", "fixture:coach-beta", "candidate"),
        ("Agent Z brokered Player Alpha's move to Club Y.", "BROKERED_TRANSFER", "fixture:agent-z", "fixture:player-alpha", "candidate"),
        ("Coach Beta clashed with Player Alpha at the football club.", "CONFLICTED_WITH", "fixture:coach-beta", "fixture:player-alpha", "candidate"),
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
