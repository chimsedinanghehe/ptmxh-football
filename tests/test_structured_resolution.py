from football_kg.extraction.structured_relations import extract_structured_pages


def page(
    title: str,
    page_id: str,
    wikidata_id: str,
    entity_type: str,
    career: dict | None = None,
) -> dict:
    return {
        "title": title,
        "page_id": page_id,
        "revision_id": f"rev-{page_id}",
        "wikidata_id": wikidata_id,
        "url": f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}",
        "retrieved_at": "2026-11-09T00:00:00+00:00",
        "source_type": "wikipedia",
        "source_license": "CC BY-SA 4.0",
        "entity_type_hint": entity_type,
        "career": career or {"senior_career": [], "managerial_career": []},
    }


def test_career_relation_resolves_to_crawled_club_wikidata_id() -> None:
    career = {
        "senior_career": [
            {
                "years": "2020–2024",
                "start_year": 2020,
                "end_year": 2024,
                "club": "Example City",
                "club_title": "Example City F.C.",
                "is_loan": False,
            }
        ],
        "managerial_career": [],
    }
    pages = [
        page("Example Player", "1", "Q1", "Person", career),
        page("Example City F.C.", "2", "Q2", "Club"),
    ]
    pages[1]["club_people"] = [{"title": "Example Player", "role": "player"}]

    entities, evidence, relations = extract_structured_pages(pages)

    assert {entity.entity_id for entity in entities} == {"wd:Q1", "wd:Q2"}
    assert len(evidence) == 2
    assert len(relations) == 1
    assert relations[0].target_id == "wd:Q2"
    assert relations[0].verification_status == "accepted"
    assert relations[0].confidence_tier == "structured_high"
    assert "club_current_player_v1" in relations[0].rule_ids


def test_club_page_links_crawled_person_without_career_table() -> None:
    person = page("Academy Player", "1", "Q1", "Person")
    club = page("Example City F.C.", "2", "Q2", "Club")
    club["club_people"] = [{"title": "Academy Player", "role": "player"}]

    entities, evidence, relations = extract_structured_pages([person, club])

    assert len(entities) == 2
    assert len(evidence) == 1
    assert len(relations) == 1
    assert relations[0].source_id == "wd:Q1"
    assert relations[0].target_id == "wd:Q2"
    assert relations[0].relation_type == "PLAYED_FOR"
    assert relations[0].verification_status == "accepted"


def test_uncrawled_club_remains_candidate_with_unresolved_id() -> None:
    career = {
        "senior_career": [
            {
                "years": "2020–2024",
                "start_year": 2020,
                "end_year": 2024,
                "club": "Unknown Club",
                "club_title": "Unknown Club F.C.",
                "is_loan": False,
            }
        ],
        "managerial_career": [],
    }

    entities, _, relations = extract_structured_pages(
        [page("Example Player", "1", "Q1", "Person", career)]
    )

    unresolved = [entity for entity in entities if entity.entity_id.startswith("unresolved:")]
    assert len(unresolved) == 1
    assert relations[0].target_id == unresolved[0].entity_id
    assert relations[0].verification_status == "candidate"
    assert relations[0].confidence_tier == "needs_review"


def test_unambiguous_wikipedia_anchor_text_becomes_entity_alias() -> None:
    player = page("Example Player", "1", "Q1", "Person")
    club = page("Brentford F.C.", "2", "Q2", "Club")
    player["anchors"] = [
        {"text": "Brentford", "title": "Brentford F.C.", "href": "/wiki/Brentford_F.C."}
    ]

    entities, _, _ = extract_structured_pages([player, club])

    brentford = next(entity for entity in entities if entity.entity_id == "wd:Q2")
    assert "Brentford" in brentford.aliases


def test_single_word_person_anchor_is_not_added_as_global_alias() -> None:
    player = page("Elijah Just", "1", "Q1", "Person")
    club = page("Example City F.C.", "2", "Q2", "Club")
    club["anchors"] = [
        {"text": "Just", "title": "Elijah Just", "href": "/wiki/Elijah_Just"}
    ]

    entities, _, _ = extract_structured_pages([player, club])

    just = next(entity for entity in entities if entity.entity_id == "wd:Q1")
    assert "Just" not in just.aliases
