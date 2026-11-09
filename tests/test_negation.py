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

