from football_kg.analysis.insights import career_stints, recruitment_ages, shared_player_pairs
from football_kg.models.entity import Entity
from football_kg.models.relation import Relation


def _person(entity_id: str, birth_date: str | None = None) -> Entity:
    return Entity(
        entity_id=entity_id,
        entity_type="Person",
        name=entity_id,
        roles=["player"],
        birth_date=birth_date,
        profile_revision_id="1" if birth_date else None,
    )


def _club(entity_id: str) -> Entity:
    return Entity(entity_id=entity_id, entity_type="Club", name=entity_id, roles=["club"])


def _career(
    player: str,
    club: str,
    *,
    relation_type: str = "PLAYED_FOR",
    method: str = "infobox",
    start_year: int | None = None,
) -> Relation:
    return Relation(
        source_id=player,
        target_id=club,
        relation_type=relation_type,
        method=method,
        start_year=start_year,
        confidence_tier="structured_high",
        verification_status="accepted",
        evidence_refs=[f"ev:{player}:{club}:{start_year}:{relation_type}"],
        source_urls=[f"https://en.wikipedia.org/wiki/{player}"],
    )


def _entities(*items: Entity) -> dict[str, Entity]:
    return {item.entity_id: item for item in items}


def test_pairs_rank_by_shared_players_and_ignore_free_text_matches() -> None:
    entities = _entities(
        _person("p1"), _person("p2"), _person("p3"), _club("a"), _club("b"), _club("c")
    )
    relations = [
        _career("p1", "a"), _career("p1", "b"),
        _career("p2", "a"), _career("p2", "b"),
        _career("p3", "a"), _career("p3", "c"),
        _career("p3", "b", method="spacy_matcher"),
    ]

    pairs = shared_player_pairs(
        career_stints(entities, relations, include_loans=True),
        club_id=None,
        min_shared=1,
        limit=10,
    )

    assert [(pair.club_a, pair.club_b, pair.shared_count) for pair in pairs] == [
        ("a", "b", 2),
        ("a", "c", 1),
    ]
    assert set(pairs[0].shared) == {"p1", "p2"}
    assert pairs[0].jaccard == 2 / 3


def test_pairs_filter_by_club_and_can_exclude_loans() -> None:
    entities = _entities(_person("p1"), _person("p2"), _club("a"), _club("b"), _club("c"))
    relations = [
        _career("p1", "a"), _career("p1", "b", relation_type="LOANED_TO"),
        _career("p2", "a"), _career("p2", "c"),
    ]

    with_loans = shared_player_pairs(
        career_stints(entities, relations, include_loans=True),
        club_id="b",
        min_shared=1,
        limit=10,
    )
    without_loans = shared_player_pairs(
        career_stints(entities, relations, include_loans=False),
        club_id="b",
        min_shared=1,
        limit=10,
    )

    assert [(pair.club_a, pair.club_b) for pair in with_loans] == [("a", "b")]
    assert without_loans == []


def test_recruitment_age_counts_each_signing_once_inside_the_window() -> None:
    entities = _entities(
        _person("young", "2000-05-01"),
        _person("old", "1980"),
        _person("unknown"),
        _person("outside", "1990-01-01"),
        _club("a"),
    )
    relations = [
        _career("young", "a", start_year=2018),
        _career("young", "a", start_year=2018, method="club_page"),
        _career("old", "a", start_year=2012),
        _career("unknown", "a", start_year=2015),
        _career("outside", "a", start_year=2009),
        _career("young", "a", start_year=2019, relation_type="LOANED_TO"),
    ]

    result = recruitment_ages(
        entities,
        career_stints(entities, relations, include_loans=True),
        from_year=2010,
        to_year=2025,
        min_signings=2,
    )

    assert result.signings_used == 2
    assert [(profile.club_id, profile.median_age) for profile in result.clubs] == [("a", 25.0)]
    assert [(signing.stint.player_id, signing.age) for signing in result.clubs[0].signings] == [
        ("young", 18),
        ("old", 32),
    ]


def test_recruitment_age_drops_clubs_below_the_sample_floor() -> None:
    entities = _entities(_person("p1", "2000"), _club("a"))
    result = recruitment_ages(
        entities,
        career_stints(entities, [_career("p1", "a", start_year=2018)], include_loans=False),
        from_year=2000,
        to_year=2025,
        min_signings=2,
    )

    assert result.clubs == []
    assert result.overall_median_age == 18.0


def test_club_page_listing_does_not_hide_an_infobox_loan() -> None:
    entities = _entities(_person("loanee"), _person("squad"), _club("a"), _club("b"))
    relations = [
        _career("loanee", "a", relation_type="LOANED_TO", start_year=2025),
        _career("loanee", "a", method="club_page"),
        _career("loanee", "b", start_year=2024),
        _career("squad", "a", method="club_page"),
        _career("squad", "b", start_year=2020),
    ]

    pairs = shared_player_pairs(
        career_stints(entities, relations, include_loans=False),
        club_id=None,
        min_shared=1,
        limit=10,
    )

    assert [set(pair.shared) for pair in pairs] == [{"squad"}]
