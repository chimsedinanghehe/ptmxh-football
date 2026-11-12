import pytest

from football_kg.extraction.text_relations import TextRelationExtractor


@pytest.mark.parametrize(
    ("sentence", "reason"),
    [
        ("Coach Alpha was not an assistant to Coach Beta.", "negation"),
        ("Player Gamma might sign for Club Y.", "hypothetical"),
        ("Player Alpha reportedly signed for Club Y.", "speculative_news"),
    ],
)
def test_semantic_filters_reject_unsupported_claims(entities, sentence: str, reason: str) -> None:
    rows, _ = TextRelationExtractor(entities).extract(sentence, "fixture://negative")
    assert rows
    assert all(str(row.verification_status) == "rejected" for row in rows)
    assert reason in {row.rejection_reason for row in rows}


def test_distant_hypothetical_does_not_reject_confirmed_transfer(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Agent Z arranged the move of Player Alpha to Club Y; he would later retire.",
        "fixture://scoped-hypothetical",
    )

    relation = next(row for row in rows if str(row.relation_type) == "BROKERED_TRANSFER")
    assert str(relation.verification_status) == "accepted"
    assert relation.rejection_reason is None


def test_negation_of_later_predicate_does_not_reject_transfer(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Player Alpha transferred to Club X, having never managed to settle.",
        "fixture://scoped-negation",
    )

    relation = next(row for row in rows if str(row.relation_type) == "TRANSFERRED_TO")
    assert str(relation.verification_status) == "accepted"
