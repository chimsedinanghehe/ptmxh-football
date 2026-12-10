import hashlib
from urllib.parse import quote

from football_kg.models.entity import Entity


def stable_entity_id(wikidata_id: str | None, page_id: str | None, name: str) -> str:
    if wikidata_id:
        return f"wd:{wikidata_id}"
    if page_id:
        return f"enwiki:{page_id}"
    digest = hashlib.sha256(name.strip().casefold().encode("utf-8")).hexdigest()[:24]
    return f"unresolved:{digest}"


def entity_from_page(page: dict[str, object], entity_type: str, roles: list[str]) -> Entity:
    title = str(page["title"])
    # The profile was parsed for entity_type_hint; it only describes an entity of that type,
    # and only a known revision can be cited for it.
    profile = dict(page.get("profile") or {})
    if page.get("entity_type_hint") != entity_type or not page.get("revision_id"):
        profile = {}
    if profile:
        profile["profile_page_id"] = str(page.get("page_id") or "") or None
        profile["profile_revision_id"] = str(page["revision_id"])
    return Entity(
        entity_id=stable_entity_id(
            str(page.get("wikidata_id") or "") or None,
            str(page.get("page_id") or "") or None,
            title,
        ),
        entity_type=entity_type,
        name=title,
        canonical_title=title,
        wikidata_id=str(page.get("wikidata_id") or "") or None,
        wikipedia_url=str(page.get("url") or "")
        or "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_")),
        roles=roles,
        first_seen_source=str(page.get("url") or "") or None,
        verification_status="candidate" if not page.get("wikidata_id") else "accepted",
        **profile,
    )


def entity_index(entities: list[Entity]) -> dict[str, Entity]:
    index: dict[str, Entity] = {}
    for entity in entities:
        for value in {entity.name, entity.canonical_title or "", *entity.aliases}:
            if value:
                index[value.casefold()] = entity
    return index

