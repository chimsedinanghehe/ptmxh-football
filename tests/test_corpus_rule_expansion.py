from football_kg.extraction.text_relations import TextRelationExtractor
from football_kg.models.entity import Entity


def _with_gamma(entities: list[Entity]) -> list[Entity]:
    return [
        *entities,
        Entity(
            entity_id="fixture:coach-gamma",
            entity_type="Person",
            name="Coach Gamma",
            roles=["coach"],
        ),
    ]


def _accepted_pairs(rows, relation: str) -> set[tuple[str, str]]:
    return {
        (row.source_id, row.target_id)
        for row in rows
        if str(row.relation_type) == relation and str(row.verification_status) == "accepted"
    }


def test_coordinated_people_before_fell_out_are_extracted(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Coach Alpha and Coach Beta fell out while managing the football club.",
        "fixture://coordinated-fell-out",
    )

    assert (
        "fixture:coach-alpha",
        "fixture:coach-beta",
    ) in _accepted_pairs(rows, "CONFLICTED_WITH")


def test_headbutted_pronoun_resolves_biography_subject(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Manager Coach Beta, who headbutted him during a football match, was banned.",
        "fixture://headbutt-pronoun",
        page_title="Player Alpha",
    )

    assert (
        "fixture:coach-beta",
        "fixture:player-alpha",
    ) in _accepted_pairs(rows, "CONFLICTED_WITH")


def test_reflexive_between_resolves_biography_subject(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "A two-team altercation followed, especially between himself and Coach Beta during the football match.",
        "fixture://self-between",
        page_title="Player Alpha",
    )

    assert frozenset({"fixture:player-alpha", "fixture:coach-beta"}) in {
        frozenset({source, target}) for source, target in _accepted_pairs(rows, "CONFLICTED_WITH")
    }


def test_accentless_surname_still_resolves_page_subject(entities) -> None:
    expanded = [
        *entities,
        Entity(
            entity_id="fixture:stephane-sessegnon",
            entity_type="Person",
            name="Stéphane Sessègnon",
            roles=["player"],
        ),
        Entity(
            entity_id="fixture:tony-pulis",
            entity_type="Person",
            name="Tony Pulis",
            roles=["coach"],
        ),
    ]
    rows, _ = TextRelationExtractor(expanded).extract(
        "Sessegnon left the club after falling out with manager Tony Pulis.",
        "fixture://accentless-surname",
        page_title="Stéphane Sessègnon",
    )

    assert (
        "fixture:stephane-sessegnon",
        "fixture:tony-pulis",
    ) in _accepted_pairs(rows, "CONFLICTED_WITH")


def test_dispute_between_requires_nearby_people(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "A dispute between the clubs ended before Coach Alpha replaced Coach Beta as manager.",
        "fixture://unnamed-dispute",
    )

    assert not _accepted_pairs(rows, "CONFLICTED_WITH")


def test_dispute_between_does_not_replace_party_with_page_subject(entities) -> None:
    people = [
        Entity(
            entity_id=f"fixture:{slug}",
            entity_type="Person",
            name=name,
            roles=["player"],
        )
        for slug, name in (
            ("noni-madueke", "Noni Madueke"),
            ("enzo-fernandez", "Enzo Fernández"),
            ("wesley-fofana", "Wesley Fofana"),
        )
    ]
    rows, _ = TextRelationExtractor([*entities, *people]).extract(
        "Noni Madueke said a dispute between teammates Enzo Fernández and Wesley Fofana would be resolved by the club.",
        "fixture://third-party-dispute",
        page_title="Noni Madueke",
    )

    assert frozenset({"fixture:enzo-fernandez", "fixture:wesley-fofana"}) in {
        frozenset({source, target}) for source, target in _accepted_pairs(rows, "CONFLICTED_WITH")
    }
    assert not any(
        "fixture:noni-madueke" in pair for pair in _accepted_pairs(rows, "CONFLICTED_WITH")
    )


def test_fell_out_of_favour_is_not_interpersonal_conflict(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Coach Alpha told Coach Beta he fell out of favour at the football club.",
        "fixture://fell-out-of-favour",
    )

    assert not _accepted_pairs(rows, "CONFLICTED_WITH")


def test_page_source_tactical_inspiration_list(entities) -> None:
    rows, _ = TextRelationExtractor(_with_gamma(entities)).extract(
        "He acknowledged inspiration from Coach Beta and Coach Gamma for his coaching philosophy.",
        "fixture://page-source-list",
        page_title="Coach Alpha",
    )

    assert _accepted_pairs(rows, "TACTICALLY_INFLUENCED_BY") == {
        ("fixture:coach-alpha", "fixture:coach-beta"),
        ("fixture:coach-alpha", "fixture:coach-gamma"),
    }


def test_page_target_tactical_influence_list(entities) -> None:
    rows, _ = TextRelationExtractor(_with_gamma(entities)).extract(
        "His tactics have influenced approaches of managers such as Coach Alpha and Coach Gamma.",
        "fixture://page-target-list",
        page_title="Coach Beta",
    )

    assert _accepted_pairs(rows, "TACTICALLY_INFLUENCED_BY") == {
        ("fixture:coach-alpha", "fixture:coach-beta"),
        ("fixture:coach-gamma", "fixture:coach-beta"),
    }


def test_sources_before_page_target_are_all_extracted(entities) -> None:
    rows, _ = TextRelationExtractor(_with_gamma(entities)).extract(
        "Coach Alpha and Coach Gamma have cited Coach Beta as an inspiration for their coaching.",
        "fixture://sources-before-target",
        page_title="Coach Beta",
    )

    assert _accepted_pairs(rows, "TACTICALLY_INFLUENCED_BY") == {
        ("fixture:coach-alpha", "fixture:coach-beta"),
        ("fixture:coach-gamma", "fixture:coach-beta"),
    }


def test_greatest_influence_before_trigger_uses_page_as_source(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Coach Beta was his greatest influence as a coach.",
        "fixture://greatest-influence",
        page_title="Coach Alpha",
    )

    assert (
        "fixture:coach-alpha",
        "fixture:coach-beta",
    ) in _accepted_pairs(rows, "TACTICALLY_INFLUENCED_BY")


def test_tactical_inspiration_before_trigger_uses_page_as_target(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Coach Alpha credited Coach Beta as a tactical inspiration.",
        "fixture://page-target-before",
        page_title="Coach Beta",
    )

    assert (
        "fixture:coach-alpha",
        "fixture:coach-beta",
    ) in _accepted_pairs(rows, "TACTICALLY_INFLUENCED_BY")


def test_page_source_tactical_style_lists_are_all_extracted(entities) -> None:
    rows, _ = TextRelationExtractor(_with_gamma(entities)).extract(
        "Coach Alpha cited the offensive styles and formations of Coach Beta and "
        "Coach Gamma as his inspirations as a manager.",
        "fixture://page-source-style-list",
        page_title="Coach Alpha",
    )

    assert _accepted_pairs(rows, "TACTICALLY_INFLUENCED_BY") == {
        ("fixture:coach-alpha", "fixture:coach-beta"),
        ("fixture:coach-alpha", "fixture:coach-gamma"),
    }


def test_page_source_idea_of_football_list_is_extracted(entities) -> None:
    rows, _ = TextRelationExtractor(_with_gamma(entities)).extract(
        "Coach Alpha cited the teams that inspired his idea of football as Coach Beta "
        "and Coach Gamma.",
        "fixture://page-source-football-idea",
        page_title="Coach Alpha",
    )

    assert _accepted_pairs(rows, "TACTICALLY_INFLUENCED_BY") == {
        ("fixture:coach-alpha", "fixture:coach-beta"),
        ("fixture:coach-alpha", "fixture:coach-gamma"),
    }


def test_possessive_tactical_inspiration_uses_page_as_target(entities) -> None:
    rows, _ = TextRelationExtractor(entities).extract(
        "Coach Alpha credited Coach Beta as his tactical inspiration.",
        "fixture://possessive-tactical-inspiration",
        page_title="Coach Beta",
    )

    assert (
        "fixture:coach-alpha",
        "fixture:coach-beta",
    ) in _accepted_pairs(rows, "TACTICALLY_INFLUENCED_BY")
