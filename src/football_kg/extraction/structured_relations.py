from typing import Any

from football_kg.extraction.resolver import entity_from_page, entity_index, stable_entity_id
from football_kg.models.entity import Entity
from football_kg.models.evidence import Evidence
from football_kg.models.membership import ManagerSpell, RosterMembership
from football_kg.models.relation import Relation


def _add_unambiguous_anchor_aliases(
    entities: dict[str, Entity], pages: list[dict[str, Any]]
) -> None:
    """Persist Wikipedia link text when it points to only one entity title."""
    targets_by_surface: dict[str, set[str]] = {}
    display_by_surface: dict[str, str] = {}
    for page in pages:
        for anchor in page.get("anchors", []):
            text = str(anchor.get("text") or "").strip()
            title = str(anchor.get("title") or "").strip()
            if not text or not title or len(text) > 100 or ":" in title:
                continue
            surface = text.casefold()
            targets_by_surface.setdefault(surface, set()).add(title.casefold())
            display_by_surface.setdefault(surface, text)

    for entity_id, entity in list(entities.items()):
        title = (entity.canonical_title or "").casefold()
        if not title:
            continue
        aliases = set(entity.aliases)
        known = {entity.name.casefold(), title, *(alias.casefold() for alias in aliases)}
        for surface, targets in targets_by_surface.items():
            if targets != {title} or surface in known:
                continue
            alias = display_by_surface[surface]
            if (
                len(alias) >= 2
                and (
                    str(entity.entity_type) != "Person"
                    or len(alias.split()) >= 2
                )
            ):
                aliases.add(alias)
                known.add(surface)
        if aliases != set(entity.aliases):
            entities[entity_id] = entity.model_copy(update={"aliases": sorted(aliases)})


def relations_from_career_rows(
    person: Entity,
    clubs: list[Entity],
    parsed: dict[str, list[dict[str, object]]],
    evidence: Evidence,
) -> list[Relation]:
    clubs_by_name = entity_index(clubs)
    result: list[Relation] = []
    for row in parsed.get("senior_career", []):
        club = clubs_by_name.get(str(row.get("club_title") or row.get("club", "")).casefold())
        if not club:
            continue
        relation_type = "LOANED_TO" if row.get("is_loan") else "PLAYED_FOR"
        result.append(
            Relation(
                source_id=person.entity_id,
                target_id=club.entity_id,
                relation_type=relation_type,
                start_year=row.get("start_year"),
                end_year=row.get("end_year"),
                temporal_granularity="year",
                method="infobox",
                rule_ids=["infobox_senior_career_v1"],
                confidence_tier="structured_high",
                verification_status="accepted",
                evidence_refs=[evidence.evidence_id],
                source_urls=[evidence.source_url],
                event_key=f"{row.get('years')}:{relation_type}",
            )
        )
    for row in parsed.get("managerial_career", []):
        club = clubs_by_name.get(str(row.get("club_title") or row.get("club", "")).casefold())
        if not club:
            continue
        result.append(
            Relation(
                source_id=person.entity_id,
                target_id=club.entity_id,
                relation_type="MANAGED_CLUB",
                start_year=row.get("start_year"),
                end_year=row.get("end_year"),
                temporal_granularity="year",
                method="infobox",
                rule_ids=["infobox_managerial_career_v1"],
                confidence_tier="structured_high",
                verification_status="accepted",
                evidence_refs=[evidence.evidence_id],
                source_urls=[evidence.source_url],
                event_key=f"{row.get('years')}:manager",
            )
        )
    return result


def extract_structured_pages(
    pages: list[dict[str, Any]],
) -> tuple[list[Entity], list[Evidence], list[Relation]]:
    """Materialize page entities first, then resolve career rows against verified clubs."""
    entities: dict[str, Entity] = {}
    evidence: dict[str, Evidence] = {}
    person_pages: list[tuple[dict[str, Any], Entity]] = []

    for page in pages:
        career = page.get("career", {})
        senior = career.get("senior_career", [])
        managerial = career.get("managerial_career", [])
        if senior or managerial or page.get("entity_type_hint") == "Person":
            roles = set(str(role) for role in page.get("person_roles", []))
            if senior:
                roles.add("player")
            if managerial:
                roles.add("coach")
            person = entity_from_page(page, "Person", sorted(roles))
            entities[person.entity_id] = person
            person_pages.append((page, person))
        elif page.get("entity_type_hint") == "Club":
            club = entity_from_page(page, "Club", ["club"])
            club = club.model_copy(update={"team_level": "senior"})
            entities[club.entity_id] = club

    # Materialize only people occupying an explicit relation target slot. This lets
    # the text linker resolve historical coaches before their own pages are crawled.
    related_people = entity_index(
        [entity for entity in entities.values() if str(entity.entity_type) == "Person"]
    )
    for page in pages:
        for mention in page.get("relation_people", []):
            title = str(mention.get("title", "")).strip()
            name = str(mention.get("name", "")).strip() or title
            role = str(mention.get("role", "coach"))
            if not title or role not in {"player", "coach"}:
                continue
            person = related_people.get(title.casefold())
            if person is None:
                person_id = stable_entity_id(None, None, title)
                person = Entity(
                    entity_id=person_id,
                    entity_type="Person",
                    name=name,
                    canonical_title=title,
                    wikipedia_url=str(mention.get("url") or "") or None,
                    roles=[role],
                    first_seen_source=str(page.get("url") or "") or None,
                    verification_status="candidate",
                )
            elif role not in person.roles:
                person = person.model_copy(update={"roles": sorted({*person.roles, role})})
            entities[person.entity_id] = person
            related_people[title.casefold()] = person
            related_people[name.casefold()] = person

    verified_clubs = [
        entity for entity in entities.values() if str(entity.entity_type) == "Club"
    ]
    clubs_by_name = entity_index(verified_clubs)
    for page, _ in person_pages:
        career = page.get("career", {})
        for section in (career.get("senior_career", []), career.get("managerial_career", [])):
            for row in section:
                club_name = str(row.get("club_title") or row.get("club", "")).strip()
                if not club_name:
                    continue
                resolved = clubs_by_name.get(club_name.casefold())
                if resolved is not None:
                    display_name = str(row.get("club") or "").strip()
                    # Rows often show a parent club's name for its academy ("Chelsea" linking to
                    # Chelsea F.C. Academy); a name another club already owns is not an alias.
                    if display_name and clubs_by_name.get(display_name.casefold()) is None:
                        current = entities[resolved.entity_id]
                        entities[resolved.entity_id] = current.model_copy(
                            update={"aliases": sorted({*current.aliases, display_name})}
                        )
                        clubs_by_name[display_name.casefold()] = current
                    continue
                club_id = stable_entity_id(None, None, club_name)
                entities.setdefault(
                    club_id,
                    Entity(
                        entity_id=club_id,
                        entity_type="Club",
                        name=club_name,
                        canonical_title=club_name,
                        roles=["club"],
                        team_level="senior",
                        first_seen_source=str(page.get("url")),
                        verification_status="candidate",
                    ),
                )

    relations: list[Relation] = []
    clubs = [entity for entity in entities.values() if str(entity.entity_type) == "Club"]
    entity_map = {entity.entity_id: entity for entity in entities.values()}
    for page, person in person_pages:
        career = page.get("career", {})
        if not career.get("senior_career") and not career.get("managerial_career"):
            continue
        item = Evidence(
            source_url=str(page.get("url")),
            page_id=str(page.get("page_id")),
            revision_id=str(page.get("revision_id")),
            section="Infobox career",
            sentence=f"Career table for {page.get('title')}",
            retrieved_at=str(page.get("retrieved_at")),
            source_type="wikipedia",
            source_license=str(page.get("source_license")),
        )
        evidence[item.evidence_id] = item
        for relation in relations_from_career_rows(person, clubs, page["career"], item):
            target = entity_map.get(relation.target_id)
            if target is None or str(target.verification_status) == "candidate":
                data = relation.model_dump(mode="json")
                data["verification_status"] = "candidate"
                data["confidence_tier"] = "needs_review"
                relation = Relation.model_validate(data)
            relations.append(relation)

    # Club pages provide an independent structured source for current managers and
    # current-squad players. Only link people whose own pages are in this crawl snapshot.
    people = [entity for entity in entities.values() if str(entity.entity_type) == "Person"]
    people_by_name = entity_index(people)
    clubs_by_name = entity_index(clubs)
    relation_index: dict[tuple[str, str, str], int] = {}
    for index, relation in enumerate(relations):
        relation_index.setdefault(
            (relation.source_id, relation.target_id, str(relation.relation_type)),
            index,
        )

    for page in pages:
        club = clubs_by_name.get(str(page.get("title", "")).casefold())
        if club is None:
            continue
        for row in page.get("club_people", []):
            role = str(row.get("role", ""))
            if role not in {"player", "coach"}:
                continue
            person = people_by_name.get(str(row.get("title", "")).casefold())
            if person is None:
                continue
            if role not in person.roles:
                person = person.model_copy(update={"roles": sorted({*person.roles, role})})
                entities[person.entity_id] = person
                people_by_name[str(row.get("title", "")).casefold()] = person

            section = "Current squad" if role == "player" else "Infobox manager"
            item = Evidence(
                source_url=str(page.get("url")),
                page_id=str(page.get("page_id")),
                revision_id=str(page.get("revision_id")),
                section=section,
                sentence=f"{club.name} lists {person.name} as its current {role}.",
                retrieved_at=str(page.get("retrieved_at")),
                source_type="wikipedia",
                source_license=str(page.get("source_license")),
            )
            evidence[item.evidence_id] = item
            relation_type = "PLAYED_FOR" if role == "player" else "MANAGED_CLUB"
            key = (person.entity_id, club.entity_id, relation_type)
            existing_index = relation_index.get(key)
            if existing_index is not None:
                existing = relations[existing_index]
                data = existing.model_dump(mode="json")
                data["evidence_refs"] = sorted({*existing.evidence_refs, item.evidence_id})
                data["source_urls"] = sorted({*existing.source_urls, item.source_url})
                data["rule_ids"] = sorted(
                    {*existing.rule_ids, f"club_current_{role}_v1"}
                )
                if str(existing.verification_status) == "candidate":
                    data["verification_status"] = "accepted"
                    data["confidence_tier"] = "structured_high"
                relations[existing_index] = Relation.model_validate(data)
                continue

            status = (
                "accepted"
                if str(person.verification_status) == "accepted"
                and str(club.verification_status) == "accepted"
                else "candidate"
            )
            relation_index[key] = len(relations)
            relations.append(
                Relation(
                    source_id=person.entity_id,
                    target_id=club.entity_id,
                    relation_type=relation_type,
                    method="club_page",
                    rule_ids=[f"club_current_{role}_v1"],
                    confidence_tier="structured_high" if status == "accepted" else "needs_review",
                    verification_status=status,
                    evidence_refs=[item.evidence_id],
                    source_urls=[item.source_url],
                    event_key=f"current:{page.get('revision_id')}",
                )
            )

    # Biography pages often identify a representative through a linked name. Keep the
    # linked person as a reviewable Agent node immediately; once that page is crawled,
    # its Wikidata/page identifier replaces the temporary title-based identifier.
    people = [entity for entity in entities.values() if str(entity.entity_type) == "Person"]
    people_by_name = entity_index(people)
    for page in pages:
        client = people_by_name.get(str(page.get("title", "")).casefold())
        if client is None or not set(client.roles).intersection({"player", "coach"}):
            continue
        for mention in page.get("agent_mentions", []):
            title = str(mention.get("title", "")).strip()
            name = str(mention.get("name", "")).strip() or title
            if not title:
                continue
            agent = people_by_name.get(title.casefold())
            if agent is None:
                agent_id = stable_entity_id(None, None, title)
                agent = Entity(
                    entity_id=agent_id,
                    entity_type="Person",
                    name=name,
                    canonical_title=title,
                    wikipedia_url=str(mention.get("url") or "") or None,
                    roles=["agent"],
                    first_seen_source=str(page.get("url") or "") or None,
                    verification_status="candidate",
                )
            elif "agent" not in agent.roles:
                agent = agent.model_copy(update={"roles": sorted({*agent.roles, "agent"})})
            entities[agent.entity_id] = agent
            people_by_name[title.casefold()] = agent
            people_by_name[name.casefold()] = agent

            if mention.get("relationship") != "represented_by":
                continue
            item = Evidence(
                source_url=str(page.get("url")),
                page_id=str(page.get("page_id")),
                revision_id=str(page.get("revision_id")),
                section="Biography",
                sentence=str(mention.get("sentence") or f"{client.name} is represented by {name}."),
                retrieved_at=str(page.get("retrieved_at")),
                source_type="wikipedia",
                source_license=str(page.get("source_license")),
            )
            evidence[item.evidence_id] = item
            status = (
                "accepted"
                if str(client.verification_status) == "accepted"
                and str(agent.verification_status) == "accepted"
                else "candidate"
            )
            relations.append(
                Relation(
                    source_id=client.entity_id,
                    target_id=agent.entity_id,
                    relation_type="REPRESENTED_BY",
                    method="wikipedia_anchor",
                    rule_ids=["explicit_agent_link_v1"],
                    confidence_tier="structured_high" if status == "accepted" else "needs_review",
                    verification_status=status,
                    evidence_refs=[item.evidence_id],
                    source_urls=[item.source_url],
                )
            )

    _add_unambiguous_anchor_aliases(entities, pages)
    return list(entities.values()), list(evidence.values()), relations


def extract_temporal_inputs(
    pages: list[dict[str, Any]], entities: list[Entity]
) -> tuple[list[RosterMembership], list[ManagerSpell], list[Evidence]]:
    """Build confirmed temporal inputs only from Wikipedia season/career tables.

    A roster row is published only when both the player and club have resolved page
    entities. Manager spells use managerial-career rows and are likewise limited to
    resolved endpoints. This keeps inference deterministic and source-backed.
    """
    by_name = entity_index(entities)
    accepted = {
        entity.entity_id
        for entity in entities
        if str(entity.verification_status) == "accepted"
    }
    memberships: dict[str, RosterMembership] = {}
    spells: dict[str, ManagerSpell] = {}
    evidence: dict[str, Evidence] = {}

    for page in pages:
        source_url = str(page.get("url") or "")
        roster_records = page.get("roster_records", [])
        if roster_records:
            first = roster_records[0]
            club_title = str(first.get("club_title") or "")
            season_id = str(first.get("season_id") or "")
            club = by_name.get(club_title.casefold())
            if (
                club
                and club.entity_id in accepted
                and str(club.entity_type) == "Club"
            ):
                item = Evidence(
                    source_url=source_url,
                    page_id=str(page.get("page_id") or "") or None,
                    revision_id=str(page.get("revision_id") or "") or None,
                    section="Squad",
                    sentence=f"{club.name} squad table for the {season_id} season.",
                    retrieved_at=str(page.get("retrieved_at") or "") or None,
                    source_type="wikipedia",
                    source_license=str(page.get("source_license") or "") or None,
                )
                evidence[item.evidence_id] = item
                for record in roster_records:
                    player = by_name.get(str(record.get("player_title") or "").casefold())
                    if (
                        player is None
                        or player.entity_id not in accepted
                        or str(player.entity_type) != "Person"
                        or "player" not in player.roles
                    ):
                        continue
                    membership = RosterMembership(
                        player_id=player.entity_id,
                        club_id=club.entity_id,
                        season_id=season_id,
                        squad_level="senior",
                        roster_status="confirmed",
                        source_url=source_url,
                        evidence_refs=[item.evidence_id],
                    )
                    memberships[membership.membership_id or ""] = membership

        coach = by_name.get(str(page.get("title") or "").casefold())
        if (
            coach is None
            or coach.entity_id not in accepted
            or "coach" not in coach.roles
        ):
            continue
        for row in page.get("career", {}).get("managerial_career", []):
            club_title = str(row.get("club_title") or row.get("club") or "")
            club = by_name.get(club_title.casefold())
            if (
                club is None
                or club.entity_id not in accepted
                or str(club.entity_type) != "Club"
            ):
                continue
            seasons = _seasons_for_managerial_row(row)
            if not seasons:
                continue
            item = Evidence(
                source_url=source_url,
                page_id=str(page.get("page_id") or "") or None,
                revision_id=str(page.get("revision_id") or "") or None,
                section="Infobox managerial career",
                sentence=(
                    f"Managerial career table lists {coach.name} at {club.name} "
                    f"for {row.get('years')} ."
                ),
                retrieved_at=str(page.get("retrieved_at") or "") or None,
                source_type="wikipedia",
                source_license=str(page.get("source_license") or "") or None,
            )
            evidence[item.evidence_id] = item
            spell = ManagerSpell(
                coach_id=coach.entity_id,
                club_id=club.entity_id,
                seasons=seasons,
                temporal_granularity="season",
                role="manager",
                source_url=source_url,
                evidence_refs=[item.evidence_id],
            )
            spells[spell.managerial_spell_id or ""] = spell

    return list(memberships.values()), list(spells.values()), list(evidence.values())


def _seasons_for_managerial_row(row: dict[str, object]) -> list[str]:
    start = row.get("start_year")
    end = row.get("end_year")
    if not isinstance(start, int):
        return []
    first = max(start, 2015)
    last_exclusive = min(end if isinstance(end, int) else 2025, 2025)
    if last_exclusive <= first:
        return []
    return [f"{year}/{str(year + 1)[-2:]}" for year in range(first, last_exclusive)]
