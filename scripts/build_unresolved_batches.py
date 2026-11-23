"""Audit unresolved entities and build targeted crawl batches without crawling pages."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any, Iterable

import yaml

from football_kg.config import load_settings
from football_kg.ingestion.mediawiki_client import MediaWikiClient
from football_kg.models.entity import Entity
from football_kg.models.relation import Relation
from football_kg.storage.parquet_store import read_table


PROJECT_ROOT = Path(__file__).resolve().parents[1]
HUMAN_QID = "Q5"
FOOTBALL_OCCUPATIONS = {"Q628099", "Q937857"}
FOOTBALL_AGENT_OCCUPATIONS = {"Q144662", "Q116764054"}
FOOTBALL_OR_TEAM_CLASSES = {
    "Q476028",  # association football club
    "Q15944511",  # association football team
    "Q28140340",  # women's association football team
    "Q103229495",  # men's association football team
    "Q6979593",  # national association football team
    "Q847017",  # sports club
    "Q12973014",  # sports team
}
CACHE_VERSION = 1
CSV_COLUMNS = (
    "priority_rank",
    "suggested_action",
    "classification_reason",
    "entity_id",
    "name",
    "canonical_title",
    "entity_type",
    "roles",
    "verification_status",
    "blocked_relation_count",
    "blocked_relation_types",
    "wikipedia_exists",
    "wikipedia_title",
    "wikipedia_page_id",
    "wikidata_id",
    "wikipedia_url",
    "is_redirect",
    "is_disambiguation",
    "instance_of",
    "instance_of_labels",
    "occupations",
    "occupation_labels",
    "alias_target_id",
    "alias_target_name",
    "already_crawled",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--nodes",
        type=Path,
        default=PROJECT_ROOT / "data/processed/nodes.parquet",
    )
    parser.add_argument(
        "--relations",
        type=Path,
        default=PROJECT_ROOT / "data/processed/candidates.parquet",
    )
    parser.add_argument(
        "--checkpoint",
        type=Path,
        default=PROJECT_ROOT / "data/raw/wikipedia/checkpoint.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "outputs/unresolved_entities.csv",
    )
    parser.add_argument(
        "--batch-dir",
        type=Path,
        default=PROJECT_ROOT / "config/resolve_batches",
    )
    parser.add_argument(
        "--cache",
        type=Path,
        default=PROJECT_ROOT / "outputs/cache/unresolved_entity_metadata.json",
    )
    parser.add_argument("--batch-size", type=int, default=1000)
    parser.add_argument(
        "--refresh-metadata",
        action="store_true",
        help="Ignore the saved metadata audit cache.",
    )
    return parser.parse_args()


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def load_cache(path: Path, refresh: bool) -> dict[str, dict[str, Any]]:
    if refresh or not path.exists():
        return {"metadata": {}, "claims": {}}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"metadata": {}, "claims": {}}
    if value.get("version") != CACHE_VERSION:
        return {"metadata": {}, "claims": {}}
    return {
        "metadata": dict(value.get("metadata", {})),
        "claims": dict(value.get("claims", {})),
    }


def save_cache(path: Path, cache: dict[str, dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": CACHE_VERSION,
        "updated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        **cache,
    }
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    temporary.replace(path)


def chunks(values: list[str], size: int = 50) -> Iterable[list[str]]:
    for start in range(0, len(values), size):
        yield values[start : start + size]


def resolve_alias(key: str, aliases: dict[str, str]) -> str:
    seen: set[str] = set()
    current = key
    while current in aliases and aliases[current] != current and current not in seen:
        seen.add(current)
        current = aliases[current]
    return current


def fetch_title_metadata(
    client: MediaWikiClient,
    titles: list[str],
    cache: dict[str, dict[str, Any]],
    cache_path: Path,
) -> None:
    metadata_cache = cache["metadata"]
    pending = [title for title in titles if title.casefold() not in metadata_cache]
    total_batches = (len(pending) + 49) // 50
    for batch_number, batch in enumerate(chunks(pending), start=1):
        payload = client._request(
            {
                "action": "query",
                "titles": "|".join(batch),
                "redirects": 1,
                "prop": "info|pageprops",
                "inprop": "url",
                "ppprop": "wikibase_item|disambiguation",
            }
        )
        query = payload.get("query", {})
        aliases = {title.casefold(): title.casefold() for title in batch}
        for item in [*query.get("normalized", []), *query.get("redirects", [])]:
            source = str(item.get("from", "")).casefold()
            target = str(item.get("to", "")).casefold()
            if source and target:
                aliases[source] = target

        pages_by_title: dict[str, dict[str, Any]] = {}
        for page in query.get("pages", []):
            page_title = str(page.get("title", ""))
            if page_title:
                pages_by_title[page_title.casefold()] = page

        for title in batch:
            original_key = title.casefold()
            canonical_key = resolve_alias(original_key, aliases)
            page = pages_by_title.get(canonical_key, {})
            pageprops = page.get("pageprops", {}) or {}
            exists = bool(page) and page.get("missing") is not True
            canonical_title = str(page.get("title", "")) if exists else ""
            metadata_cache[original_key] = {
                "requested_title": title,
                "exists": exists,
                "canonical_title": canonical_title,
                "page_id": str(page.get("pageid", "")) if exists else "",
                "wikidata_id": str(pageprops.get("wikibase_item", "")) if exists else "",
                "url": str(page.get("fullurl", "")) if exists else "",
                "is_redirect": bool(canonical_title and canonical_title.casefold() != original_key),
                "is_disambiguation": "disambiguation" in pageprops,
            }
        save_cache(cache_path, cache)
        print(f"MediaWiki metadata batch {batch_number}/{total_batches}")


def claim_item_ids(entity: dict[str, Any], property_id: str) -> list[str]:
    result: list[str] = []
    for claim in entity.get("claims", {}).get(property_id, []):
        value = claim.get("mainsnak", {}).get("datavalue", {}).get("value", {})
        item_id = str(value.get("id", "")) if isinstance(value, dict) else ""
        if item_id and item_id not in result:
            result.append(item_id)
    return result


def fetch_claims(
    client: MediaWikiClient,
    qids: Iterable[str],
    cache: dict[str, dict[str, Any]],
    cache_path: Path,
) -> None:
    claims_cache = cache["claims"]
    pending = sorted({qid for qid in qids if qid and qid not in claims_cache})
    total_batches = (len(pending) + 49) // 50
    for batch_number, batch in enumerate(chunks(pending), start=1):
        payload = client._request(
            {
                "action": "wbgetentities",
                "ids": "|".join(batch),
                "props": "claims|labels",
                "languages": "en",
            },
            api_url="https://www.wikidata.org/w/api.php",
        )
        for qid in batch:
            entity = payload.get("entities", {}).get(qid, {})
            claims_cache[qid] = {
                "label": str(entity.get("labels", {}).get("en", {}).get("value", "")),
                "P31": claim_item_ids(entity, "P31"),
                "P106": claim_item_ids(entity, "P106"),
                "P279": claim_item_ids(entity, "P279"),
            }
        save_cache(cache_path, cache)
        print(f"Wikidata claims batch {batch_number}/{total_batches}")


def fetch_claim_hierarchy(
    client: MediaWikiClient,
    root_qids: list[str],
    cache: dict[str, dict[str, Any]],
    cache_path: Path,
    depth: int = 4,
) -> None:
    frontier = set(root_qids)
    seen: set[str] = set()
    for _ in range(depth):
        fetch_claims(client, frontier, cache, cache_path)
        next_frontier: set[str] = set()
        for qid in frontier:
            seen.add(qid)
            next_frontier.update(cache["claims"].get(qid, {}).get("P279", []))
        frontier = next_frontier - seen
        if not frontier:
            break


def is_class_or_subclass(
    qid: str,
    targets: set[str],
    claims_cache: dict[str, dict[str, Any]],
    seen: set[str] | None = None,
) -> bool:
    if qid in targets:
        return True
    visited = set() if seen is None else seen
    if qid in visited:
        return False
    visited.add(qid)
    return any(
        is_class_or_subclass(parent, targets, claims_cache, visited)
        for parent in claims_cache.get(qid, {}).get("P279", [])
    )


def accepted_indexes(
    entities: list[Entity],
) -> tuple[dict[str, Entity], dict[str, Entity]]:
    by_qid: dict[str, Entity] = {}
    by_title: dict[str, Entity] = {}
    for entity in entities:
        if str(entity.verification_status) != "accepted":
            continue
        if entity.wikidata_id:
            by_qid[entity.wikidata_id] = entity
        for value in {entity.name, entity.canonical_title or "", *entity.aliases}:
            if value:
                by_title[value.casefold()] = entity
    return by_qid, by_title


def classify(
    entity: Entity,
    metadata: dict[str, Any],
    claims_cache: dict[str, dict[str, Any]],
    accepted_by_qid: dict[str, Entity],
    accepted_by_title: dict[str, Entity],
    completed_titles: set[str],
) -> tuple[str, str, Entity | None]:
    qid = str(metadata.get("wikidata_id", ""))
    canonical_title = str(metadata.get("canonical_title", ""))
    existing = accepted_by_qid.get(qid) if qid else None
    if existing is None:
        existing = accepted_by_title.get(canonical_title.casefold()) if canonical_title else None
    if existing is None:
        existing = accepted_by_title.get((entity.canonical_title or entity.name).casefold())
    if existing is not None and existing.entity_id != entity.entity_id:
        return "alias", "matches_existing_accepted_entity", existing
    if not metadata.get("exists"):
        return "review", "wikipedia_page_missing", None
    if metadata.get("is_disambiguation"):
        return "review", "wikipedia_disambiguation_page", None
    if not qid:
        return "review", "wikipedia_page_has_no_wikidata_id", None

    claims = claims_cache.get(qid, {})
    instance_ids = set(claims.get("P31", []))
    occupation_ids = set(claims.get("P106", []))
    action = "review"
    reason = "wikidata_type_uncertain"
    if str(entity.entity_type) == "Person":
        if HUMAN_QID not in instance_ids:
            action, reason = "reject", "wikidata_item_is_not_human"
        elif set(entity.roles).intersection({"player", "coach"}):
            if occupation_ids & FOOTBALL_OCCUPATIONS:
                action, reason = "crawl", "verified_football_person"
            elif occupation_ids:
                action, reason = "reject", "human_has_no_football_occupation"
            else:
                action, reason = "review", "human_occupation_missing"
        elif "agent" in entity.roles:
            if occupation_ids & FOOTBALL_AGENT_OCCUPATIONS:
                action, reason = "crawl", "verified_football_or_sports_agent"
            else:
                action, reason = "review", "human_agent_role_not_confirmed"
        else:
            action, reason = "review", "human_role_not_confirmed"
    elif str(entity.entity_type) == "Club":
        verified_club = any(
            is_class_or_subclass(item_id, FOOTBALL_OR_TEAM_CLASSES, claims_cache)
            for item_id in instance_ids
        )
        if verified_club:
            action, reason = "crawl", "verified_football_club_or_team"
        elif instance_ids:
            action, reason = "reject", "wikidata_item_is_not_football_club_or_team"
        else:
            action, reason = "review", "wikidata_instance_type_missing"

    already_crawled = {
        (entity.canonical_title or entity.name).casefold(),
        canonical_title.casefold(),
    }.intersection(completed_titles)
    if action == "crawl" and already_crawled:
        return "review", "already_crawled_but_still_unresolved", None
    return action, reason, None


def labels_for(qids: Iterable[str], claims_cache: dict[str, dict[str, Any]]) -> str:
    return " | ".join(
        claims_cache.get(qid, {}).get("label", "") or qid for qid in qids
    )


def write_inventory(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows({column: row.get(column, "") for column in CSV_COLUMNS} for row in rows)


def write_action_views(output: Path, rows: list[dict[str, Any]]) -> None:
    for action in ("crawl", "alias", "reject", "review"):
        action_path = output.with_name(f"unresolved_{action}.csv")
        write_inventory(action_path, [row for row in rows if row["suggested_action"] == action])


def write_batches(batch_dir: Path, rows: list[dict[str, Any]], batch_size: int) -> list[Path]:
    if not 1 <= batch_size <= 1000:
        raise ValueError("batch size must be between 1 and 1000")
    batch_dir.mkdir(parents=True, exist_ok=True)
    for old_path in batch_dir.glob("batch_*.yaml"):
        old_path.unlink()
    crawl_rows = [row for row in rows if row["suggested_action"] == "crawl"]
    written: list[Path] = []
    for index, batch in enumerate(
        [crawl_rows[start : start + batch_size] for start in range(0, len(crawl_rows), batch_size)],
        start=1,
    ):
        path = batch_dir / f"batch_{index:03d}.yaml"
        payload = {"resolve_batch": [{"title": row["wikipedia_title"]} for row in batch]}
        path.write_text(
            yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        written.append(path)
    return written


def main() -> None:
    args = parse_args()
    load_env(PROJECT_ROOT / ".env")
    entities = list(read_table(args.nodes, Entity))
    relations = list(read_table(args.relations, Relation))
    unresolved = [
        entity
        for entity in entities
        if entity.entity_id.startswith("unresolved:")
        or str(entity.verification_status) != "accepted"
    ]
    unresolved_ids = {entity.entity_id for entity in unresolved}

    blocked_counts: Counter[str] = Counter()
    blocked_types: dict[str, Counter[str]] = defaultdict(Counter)
    for relation in relations:
        if str(relation.verification_status) != "candidate":
            continue
        for entity_id in {relation.source_id, relation.target_id} & unresolved_ids:
            blocked_counts[entity_id] += 1
            blocked_types[entity_id][str(relation.relation_type)] += 1

    completed_titles: set[str] = set()
    if args.checkpoint.exists():
        checkpoint = json.loads(args.checkpoint.read_text(encoding="utf-8"))
        completed_titles = {
            str(title).casefold() for title in checkpoint.get("completed", []) if str(title).strip()
        }

    titles = list(
        dict.fromkeys((entity.canonical_title or entity.name).strip() for entity in unresolved)
    )
    cache = load_cache(args.cache, args.refresh_metadata)
    settings = load_settings(PROJECT_ROOT / "config/project.yaml")
    with MediaWikiClient(
        api_url=settings.crawl.api_url,
        timeout_seconds=settings.crawl.timeout_seconds,
        retries=settings.crawl.retries,
        min_delay_seconds=settings.crawl.min_delay_seconds,
        maxlag_seconds=settings.crawl.maxlag_seconds,
    ) as client:
        fetch_title_metadata(client, titles, cache, args.cache)
        qids = [
            str(cache["metadata"].get(title.casefold(), {}).get("wikidata_id", ""))
            for title in titles
        ]
        fetch_claims(client, qids, cache, args.cache)
        instance_ids = sorted(
            {
                instance_id
                for qid in qids
                for instance_id in cache["claims"].get(qid, {}).get("P31", [])
            }
        )
        fetch_claim_hierarchy(client, instance_ids, cache, args.cache)
        occupation_ids = sorted(
            {
                occupation_id
                for qid in qids
                for occupation_id in cache["claims"].get(qid, {}).get("P106", [])
            }
        )
        fetch_claims(client, occupation_ids, cache, args.cache)

    accepted_by_qid, accepted_by_title = accepted_indexes(entities)
    rows: list[dict[str, Any]] = []
    for entity in unresolved:
        title = (entity.canonical_title or entity.name).strip()
        metadata = cache["metadata"].get(title.casefold(), {})
        action, reason, alias_target = classify(
            entity,
            metadata,
            cache["claims"],
            accepted_by_qid,
            accepted_by_title,
            completed_titles,
        )
        qid = str(metadata.get("wikidata_id", ""))
        claims = cache["claims"].get(qid, {})
        instance_ids = list(claims.get("P31", []))
        occupation_ids = list(claims.get("P106", []))
        canonical_title = str(metadata.get("canonical_title", ""))
        rows.append(
            {
                "priority_rank": 0,
                "suggested_action": action,
                "classification_reason": reason,
                "entity_id": entity.entity_id,
                "name": entity.name,
                "canonical_title": title,
                "entity_type": str(entity.entity_type),
                "roles": " | ".join(entity.roles),
                "verification_status": str(entity.verification_status),
                "blocked_relation_count": blocked_counts[entity.entity_id],
                "blocked_relation_types": " | ".join(
                    f"{relation_type}:{count}"
                    for relation_type, count in blocked_types[entity.entity_id].most_common()
                ),
                "wikipedia_exists": bool(metadata.get("exists")),
                "wikipedia_title": canonical_title,
                "wikipedia_page_id": str(metadata.get("page_id", "")),
                "wikidata_id": qid,
                "wikipedia_url": str(metadata.get("url", "")),
                "is_redirect": bool(metadata.get("is_redirect")),
                "is_disambiguation": bool(metadata.get("is_disambiguation")),
                "instance_of": " | ".join(instance_ids),
                "instance_of_labels": labels_for(instance_ids, cache["claims"]),
                "occupations": " | ".join(occupation_ids),
                "occupation_labels": labels_for(occupation_ids, cache["claims"]),
                "alias_target_id": alias_target.entity_id if alias_target else "",
                "alias_target_name": alias_target.name if alias_target else "",
                "already_crawled": bool(
                    {title.casefold(), canonical_title.casefold()}.intersection(completed_titles)
                ),
            }
        )

    # A single Wikidata item only needs one crawl slot. Keep the highest-impact row
    # as the representative and classify the remaining surfaces as aliases.
    crawl_by_qid: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if row["suggested_action"] == "crawl" and row["wikidata_id"]:
            crawl_by_qid[row["wikidata_id"]].append(row)
    for duplicate_rows in crawl_by_qid.values():
        duplicate_rows.sort(
            key=lambda row: (-int(row["blocked_relation_count"]), str(row["canonical_title"]).casefold())
        )
        representative = duplicate_rows[0]
        for duplicate in duplicate_rows[1:]:
            duplicate["suggested_action"] = "alias"
            duplicate["classification_reason"] = "shares_wikidata_id_with_crawl_representative"
            duplicate["alias_target_id"] = representative["entity_id"]
            duplicate["alias_target_name"] = representative["name"]

    action_order = {"crawl": 0, "alias": 1, "review": 2, "reject": 3}
    rows.sort(
        key=lambda row: (
            action_order[str(row["suggested_action"])],
            -int(row["blocked_relation_count"]),
            str(row["canonical_title"]).casefold(),
        )
    )
    for rank, row in enumerate(rows, start=1):
        row["priority_rank"] = rank

    write_inventory(args.output, rows)
    write_action_views(args.output, rows)
    batch_paths = write_batches(args.batch_dir, rows, args.batch_size)
    action_counts = Counter(str(row["suggested_action"]) for row in rows)
    summary = {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "unresolved_entities": len(rows),
        "candidate_relations": sum(str(row.verification_status) == "candidate" for row in relations),
        "blocked_relation_references": sum(blocked_counts.values()),
        "actions": dict(sorted(action_counts.items())),
        "crawl_batches": len(batch_paths),
        "batch_size": args.batch_size,
        "inventory": str(args.output.relative_to(PROJECT_ROOT)).replace("\\", "/"),
        "batch_directory": str(args.batch_dir.relative_to(PROJECT_ROOT)).replace("\\", "/"),
    }
    summary_path = args.output.with_name("unresolved_summary.json")
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
