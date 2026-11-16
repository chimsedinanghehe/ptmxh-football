import json
import logging
from pathlib import Path
from typing import Iterable

from football_kg.ingestion.discovery_index import upsert_discovery_page
from football_kg.ingestion.mediawiki_client import MediaWikiClient
from football_kg.ingestion.seed_discovery import frontier_discovery_entry

LOGGER = logging.getLogger(__name__)


def crawl_titles(
    titles: Iterable[str],
    client: MediaWikiClient,
    output_dir: str | Path,
    limit: int | None = None,
    resume: bool = True,
    force_refresh: bool = False,
) -> dict[str, object]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    checkpoint_path = output_dir / "checkpoint.json"
    discovery_index_path = output_dir / "discovered_links.json"
    completed: set[str] = set()
    active_files: set[str] = set()
    if resume and checkpoint_path.exists():
        checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        completed = set(checkpoint.get("completed", []))
        active_files = set(checkpoint.get("files", []))
    selected = list(titles)[:limit] if limit else list(titles)
    successes: list[dict[str, object]] = []
    failures: list[dict[str, str]] = []
    cache_hits = 0
    for title in selected:
        if title in completed and resume:
            existing = next(output_dir.glob(f"*_{_filename(title)}.json"), None)
            if existing:
                active_files.add(existing.name)
                successes.append({"title": title, "status": "checkpoint"})
                continue
        try:
            page = client.fetch_page(title, force_refresh=force_refresh)
            cache_hits += int(bool(page.get("cache_hit")))
            destination = output_dir / f"{page['page_id']}_{_filename(page['title'])}.json"
            destination.write_text(
                json.dumps(page, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
            )
            upsert_discovery_page(
                discovery_index_path,
                title,
                page,
                entry_builder=frontier_discovery_entry,
            )
            completed.add(title)
            active_files.add(destination.name)
            checkpoint_path.write_text(
                json.dumps(
                    {"completed": sorted(completed), "files": sorted(active_files)},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            successes.append(
                {
                    "title": title,
                    "page_id": page["page_id"],
                    "revision_id": page["revision_id"],
                    "cache_hit": page["cache_hit"],
                }
            )
        except Exception as exc:  # preserve checkpoint and continue with independent pages
            LOGGER.exception("Failed to crawl %s", title)
            failures.append({"title": title, "error": str(exc)})
    checkpoint_path.write_text(
        json.dumps(
            {"completed": sorted(completed), "files": sorted(active_files)},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return {
        "requested": len(selected),
        "succeeded": len(successes),
        "new_pages": sum(item.get("status") != "checkpoint" for item in successes),
        "failed": len(failures),
        "cache_hits": cache_hits,
        "pages": successes,
        "failures": failures,
        "active_files": len(active_files),
    }


def _filename(title: str) -> str:
    return "".join(char if char.isalnum() else "_" for char in title).strip("_")[:80]
