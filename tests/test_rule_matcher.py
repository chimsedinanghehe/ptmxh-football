import pytest

from football_kg.extraction.text_relations import TextRelationExtractor
from football_kg.models.entity import Entity


@pytest.mark.parametrize(
    ("sentence", "relation", "source", "target", "status"),
    [
        (
            "Player Alpha played for Club X.",
            "PLAYED_FOR",
            "fixture:player-alpha",
            "fixture:club-x",
            "accepted",
        ),
        (
            "Coach Beta was appointed manager of Club X.",
            "MANAGED_CLUB",
            "fixture:coach-beta",
            "fixture:club-x",
            "accepted",
        ),
        (
            "Player Alpha joined Club Y on loan.",
            "LOANED_TO",
            "fixture:player-alpha",
            "fixture:club-y",
            "accepted",
        ),
        (
            "Player Beta signed for Club Y.",
            "TRANSFERRED_TO",
            "fixture:player-beta",
            "fixture:club-y",
            "accepted",
        ),
        (
            "Coach Alpha served as assistant to Coach Beta.",
            "ASSISTANT_TO",
            "fixture:coach-alpha",
            "fixture:coach-beta",
            "accepted",
        ),
        (
            "Coach Beta was assisted by Coach Alpha.",
            "ASSISTANT_TO",
            "fixture:coach-alpha",
            "fixture:coach-beta",
            "accepted",
        ),
        (
            "Coach Alpha was tactically influenced by Coach Beta.",
            "TACTICALLY_INFLUENCED_BY",
            "fixture:coach-alpha",
            "fixture:coach-beta",
            "accepted",
        ),
        (
            "Agent Z brokered Player Alpha's move to Club Y.",
            "BROKERED_TRANSFER",
            "fixture:agent-z",
            "fixture:player-alpha",
            "accepted",
        ),
        (
            "Coach Beta clashed with Player Alpha at the football club.",
            "CONFLICTED_WITH",
            "fixture:coach-beta",
            "fixture:player-alpha",
            "accepted",
        ),
        (
            "Player Alpha is represented by Agent Z.",
            "REPRESENTED_BY",
            "fixture:player-alpha",
            "fixture:agent-z",
            "accepted",
        ),
        (
            "Agent Z represents Player Alpha.",
            "REPRESENTED_BY",
            "fixture:player-alpha",
            "fixture:agent-z",
            "accepted",
        ),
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


def test_relation_arguments_prefer_accepted_name_over_generic_candidate() -> None:
    entities = [
        Entity(
            entity_id="coach:ancelotti",
            entity_type="Person",
            name="Carlo Ancelotti",
            aliases=["Ancelotti"],
            roles=["coach"],
        ),
        Entity(
            entity_id="unresolved:manager",
            entity_type="Person",
            name="manager",
            roles=["coach"],
            verification_status="candidate",
        ),
        Entity(
            entity_id="coach:liedholm",
            entity_type="Person",
            name="Nils Liedholm",
            roles=["coach"],
        ),
    ]

    rows, _ = TextRelationExtractor(entities).extract(
        "Ancelotti has cited his former manager Nils Liedholm as a major influence.",
        "fixture://accepted-argument",
        page_title="Carlo Ancelotti",
    )

    relation = next(row for row in rows if str(row.relation_type) == "TACTICALLY_INFLUENCED_BY")
    assert relation.source_id == "coach:ancelotti"
    assert relation.target_id == "coach:liedholm"
    assert str(relation.verification_status) == "accepted"


def test_conflict_does_not_skip_unresolved_named_counterpart() -> None:
    entities = [
        Entity(
            entity_id="player:balotelli",
            entity_type="Person",
            name="Mario Balotelli",
            aliases=["Balotelli"],
            roles=["player"],
        ),
        Entity(
            entity_id="unresolved:mulumbu",
            entity_type="Person",
            name="Youssouf Mulumbu",
            roles=["player"],
            verification_status="candidate",
        ),
        Entity(
            entity_id="coach:mancini",
            entity_type="Person",
            name="Roberto Mancini",
            roles=["coach"],
        ),
    ]

    rows, _ = TextRelationExtractor(entities).extract(
        "Balotelli clashed with Youssouf Mulumbu, which manager Roberto Mancini described as unfair.",
        "fixture://named-candidate",
        page_title="Mario Balotelli",
    )
    conflicts = [row for row in rows if str(row.relation_type) == "CONFLICTED_WITH"]

    assert conflicts
    assert all("coach:mancini" not in {row.source_id, row.target_id} for row in conflicts)
    assert any(
        "unresolved:mulumbu" in {row.source_id, row.target_id}
        and str(row.verification_status) == "candidate"
        for row in conflicts
    )


@pytest.mark.parametrize(
    ("sentence", "page_title", "source_id", "target_id"),
    [
        (
            "Coach Alpha learned many things about coaching from Coach Beta.",
            "Coach Alpha",
            "fixture:coach-alpha",
            "fixture:coach-beta",
        ),
        (
            "Coach Alpha named Coach Beta as his biggest influence.",
            "Coach Alpha",
            "fixture:coach-alpha",
            "fixture:coach-beta",
        ),
        (
            "Coach Alpha's main influences as a manager are Coach Beta.",
            "Coach Alpha",
            "fixture:coach-alpha",
            "fixture:coach-beta",
        ),
        (
            "Coach Alpha watched Coach Beta and was greatly influenced by his tactics.",
            "Coach Beta",
            "fixture:coach-alpha",
            "fixture:coach-beta",
        ),
    ],
)
def test_additional_tactical_influence_phrases(
    entities, sentence: str, page_title: str, source_id: str, target_id: str
) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        sentence,
        "fixture://tactical-coverage",
        page_title=page_title,
    )

    assert any(
        str(row.relation_type) == "TACTICALLY_INFLUENCED_BY"
        and str(row.verification_status) == "accepted"
        and row.source_id == source_id
        and row.target_id == target_id
        for row in rows
    )


def test_loan_does_not_create_transfer(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Player Alpha joined Club Y on loan.", "fixture://rules"
    )
    assert {
        str(row.relation_type) for row in rows if str(row.verification_status) != "rejected"
    } == {"LOANED_TO"}


def test_repeated_same_entity_does_not_create_self_loop(entities) -> None:
    rows, evidence = TextRelationExtractor(entities).extract(
        "Club X was appointed manager of Club X.", "fixture://self-loop"
    )

    assert rows == []
    assert evidence == []


def test_unresolved_rule_hit_does_not_emit_placeholder_edge(entities) -> None:
    rows, evidence = TextRelationExtractor(entities).extract(
        "Coach Beta signed for Coach Alpha.",
        "fixture://unresolved-placeholder",
    )

    assert rows == []
    assert evidence == []


def test_managed_to_is_not_a_managed_club_relation(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Coach Beta managed to beat Club X.", "fixture://managed-to"
    )

    assert not [row for row in rows if str(row.relation_type) == "MANAGED_CLUB"]


def test_page_subject_does_not_leak_to_family_member(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Alpha's grandson has also played for Club X.",
        "fixture://family-member",
        page_title="Player Alpha",
    )

    assert not [row for row in rows if str(row.relation_type) == "PLAYED_FOR"]


def test_announced_signing_uses_biography_subject_as_player(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Club X announced the signing of Player Alpha on a five-year contract.",
        "fixture://announced-signing",
        page_title="Player Alpha",
    )

    relation = next(row for row in rows if str(row.relation_type) == "TRANSFERRED_TO")
    assert relation.source_id == "fixture:player-alpha"
    assert relation.target_id == "fixture:club-x"


def test_joined_for_fee_is_transfer_not_loan(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Player Alpha joined Club X for a reported fee of EUR 20m.",
        "fixture://joined-for-fee",
    )

    transfer = next(row for row in rows if str(row.relation_type) == "TRANSFERRED_TO")
    assert str(transfer.verification_status) == "accepted"
    assert not [
        row
        for row in rows
        if str(row.relation_type) == "LOANED_TO" and str(row.verification_status) != "rejected"
    ]


def test_joined_youth_academy_is_not_transfer(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Player Alpha joined Club X at the age of eight and later signed a contract.",
        "fixture://joined-academy",
    )

    transfer = next(row for row in rows if str(row.relation_type) == "TRANSFERRED_TO")
    assert str(transfer.verification_status) == "rejected"
    assert transfer.rejection_reason == "non_transfer_context"


def test_transfer_does_not_borrow_previous_player_or_origin_club(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Player Alpha departed, and Sokratis joined the club from Club Y for a fee.",
        "fixture://wrong-transfer-endpoints",
    )

    assert not [
        row
        for row in rows
        if str(row.relation_type) == "TRANSFERRED_TO"
        and str(row.verification_status) != "rejected"
    ]


def test_joined_contract_does_not_use_later_match_opponent_as_club(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Player Alpha joined on a two-year contract and debuted in a match versus Club Y.",
        "fixture://later-opponent",
    )

    assert not [
        row
        for row in rows
        if str(row.relation_type) == "TRANSFERRED_TO"
        and str(row.verification_status) != "rejected"
    ]


@pytest.mark.parametrize(
    "sentence",
    [
        "Player Alpha was due to sign for Club Y, but opted not to sign.",
        "Player Alpha agreed to join Club Y on a permanent deal.",
        "Player Alpha was linked with a deal to join Club Y, but the deal fell through.",
    ],
)
def test_uncompleted_transfer_language_is_not_accepted(entities, sentence: str) -> None:
    rows, _ = TextRelationExtractor(entities).extract(sentence, "fixture://uncompleted-transfer")

    assert not [
        row
        for row in rows
        if str(row.relation_type) == "TRANSFERRED_TO"
        and str(row.verification_status) != "rejected"
    ]


def test_conflict_departure_keeps_club_and_counterpart_context(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Player Alpha left Club X after falling out with Coach Beta.",
        "fixture://conflict-departure",
    )

    relation = next(row for row in rows if str(row.relation_type) == "LEFT_CLUB_DUE_TO_CONFLICT")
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

    relation = next(row for row in rows if str(row.relation_type) == "LEFT_CLUB_DUE_TO_CONFLICT")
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

    relation = next(row for row in rows if str(row.relation_type) == "LEFT_CLUB_DUE_TO_CONFLICT")
    assert relation.target_id == "fixture:club-x"
    assert relation.context_club_id == "fixture:club-y"


def test_wikipedia_assistant_as_possessive_direction(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Coach Beta appointed Coach Alpha as his assistant manager.",
        "fixture://wikipedia-assistant",
        page_title="Coach Beta",
    )

    relation = next(row for row in rows if str(row.relation_type) == "ASSISTANT_TO")
    assert relation.source_id == "fixture:coach-alpha"
    assert relation.target_id == "fixture:coach-beta"


def test_wikipedia_inflected_tactical_influence_matches_dependency_rule(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Coach Alpha's tactics are influenced by Coach Beta.",
        "fixture://wikipedia-tactics",
    )

    relation = next(row for row in rows if str(row.relation_type) == "TACTICALLY_INFLUENCED_BY")
    assert relation.source_id == "fixture:coach-alpha"
    assert relation.target_id == "fixture:coach-beta"


def test_coordinated_tactical_targets_are_all_extracted(entities) -> None:
    expanded = [
        *entities,
        Entity(
            entity_id="fixture:coach-gamma",
            entity_type="Person",
            name="Coach Gamma",
            roles=["coach"],
        ),
        Entity(
            entity_id="fixture:coach-delta",
            entity_type="Person",
            name="Coach Delta",
            roles=["coach"],
        ),
    ]
    rows, _ = TextRelationExtractor(expanded).extract(
        "Coach Alpha's tactics are influenced by Coach Beta, Coach Gamma, and Coach Delta.",
        "fixture://wikipedia-coordinated-tactics",
    )

    targets = {
        row.target_id for row in rows if str(row.relation_type) == "TACTICALLY_INFLUENCED_BY"
    }
    assert targets == {
        "fixture:coach-beta",
        "fixture:coach-gamma",
        "fixture:coach-delta",
    }


def test_wikipedia_possessive_agent_relation(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Player Alpha said his agent Agent Z handled the talks.",
        "fixture://wikipedia-agent",
    )

    relation = next(row for row in rows if str(row.relation_type) == "REPRESENTED_BY")
    assert relation.source_id == "fixture:player-alpha"
    assert relation.target_id == "fixture:agent-z"


def test_agent_client_list_creates_multiple_representation_relations(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Agent Z's clients include Player Alpha and Player Beta.",
        "fixture://wikipedia-agent-clients",
        page_title="Agent Z",
    )

    sources = {
        row.source_id
        for row in rows
        if str(row.relation_type) == "REPRESENTED_BY" and str(row.verification_status) == "accepted"
    }
    assert sources == {"fixture:player-alpha", "fixture:player-beta"}
    assert {row.target_id for row in rows if str(row.relation_type) == "REPRESENTED_BY"} == {
        "fixture:agent-z"
    }


def test_agent_oversaw_transfer_is_brokered_transfer(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Agent Z oversaw the transfer of Player Alpha from Club X to Club Y.",
        "fixture://wikipedia-agent-transfer",
        page_title="Agent Z",
    )

    relation = next(row for row in rows if str(row.relation_type) == "BROKERED_TRANSFER")
    assert relation.source_id == "fixture:agent-z"
    assert relation.target_id == "fixture:player-alpha"
    assert relation.context_club_id == "fixture:club-y"
    assert str(relation.verification_status) == "accepted"


def test_wikipedia_plural_dispute_relation(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Coach Beta had disputes with Player Alpha at the football club.",
        "fixture://wikipedia-conflict",
    )

    relation = next(row for row in rows if str(row.relation_type) == "CONFLICTED_WITH")
    assert relation.source_id == "fixture:coach-beta"
    assert relation.target_id == "fixture:player-alpha"


@pytest.mark.parametrize(
    ("sentence", "source", "target"),
    [
        (
            "Coach Alpha became embroiled in a war of words with Coach Beta at the football club.",
            "fixture:coach-alpha",
            "fixture:coach-beta",
        ),
        (
            "An altercation between Player Alpha and Coach Beta occurred during the match.",
            "fixture:player-alpha",
            "fixture:coach-beta",
        ),
        (
            "Player Alpha bites Coach Beta during a football match.",
            "fixture:player-alpha",
            "fixture:coach-beta",
        ),
        (
            "Player Alpha maintained a fierce rivalry with Coach Beta as club captain.",
            "fixture:player-alpha",
            "fixture:coach-beta",
        ),
    ],
)
def test_additional_conflict_language(entities, sentence, source, target) -> None:
    rows, _ = TextRelationExtractor(entities).extract(sentence, "fixture://conflict-v2")

    relation = next(row for row in rows if str(row.relation_type) == "CONFLICTED_WITH")
    assert {relation.source_id, relation.target_id} == {source, target}
    assert str(relation.verification_status) == "accepted"


@pytest.mark.parametrize(
    "sentence",
    [
        "Coach Alpha learnt from Coach Beta and used the same tactical style.",
        "Coach Alpha studied the training methods of Coach Beta.",
        "Coach Alpha cited Coach Beta as a major influence on his coaching philosophy.",
    ],
)
def test_additional_tactical_influence_language(entities, sentence) -> None:
    rows, _ = TextRelationExtractor(entities).extract(sentence, "fixture://tactical-v2")

    relation = next(row for row in rows if str(row.relation_type) == "TACTICALLY_INFLUENCED_BY")
    assert relation.source_id == "fixture:coach-alpha"
    assert relation.target_id == "fixture:coach-beta"
    assert str(relation.verification_status) == "accepted"


def test_wikipedia_conflict_before_departure_order(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "After clashing with Coach Beta, Player Alpha agreed to leave Club X.",
        "fixture://wikipedia-conflict-departure",
    )

    relation = next(row for row in rows if str(row.relation_type) == "LEFT_CLUB_DUE_TO_CONFLICT")
    assert relation.source_id == "fixture:player-alpha"
    assert relation.target_id == "fixture:club-x"
    assert relation.context_person_id == "fixture:coach-beta"
