import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import typer

from football_kg.analysis.batch_growth import (
    calculate_relation_growth,
    finish_crawl_batch,
    start_crawl_batch,
)
from football_kg.analysis.batch import load_node_metrics, run_analytics_batch
from football_kg.analysis.export_visuals import export_count_plots
from football_kg.analysis.statistics import (
    build_graph_summary,
    entity_summary,
    relation_summary,
    source_summary,
    temporal_summary,
)
from football_kg.config import load_settings
from football_kg.demo import run_fixture_demo
from football_kg.evaluation.annotation_io import read_annotations
from football_kg.evaluation.precision_report import score_annotations
from football_kg.evaluation.quality_metrics import (
    entity_linking_metrics,
    ner_metrics,
    per_type_frame,
    read_csv,
    relation_extraction_metrics,
    schema_quality_metrics,
)
from football_kg.evaluation.sampling import annotation_rows, stratified_sample
from football_kg.extraction.coach_player_inference import infer_coached_players
from football_kg.extraction.deduplicator import deduplicate_relations
from football_kg.extraction.export_graph import export_evidence_review
from football_kg.extraction.quality_gates import accepted_relations, validate_graph
from football_kg.extraction.structured_relations import (
    extract_structured_pages,
    extract_temporal_inputs,
)
from football_kg.extraction.teammate_inference import infer_teammates
from football_kg.extraction.text_relations import TextRelationExtractor
from football_kg.ingestion.crawler import crawl_titles
from football_kg.ingestion.mediawiki_client import MediaWikiClient
from football_kg.ingestion.seed_discovery import (
    configured_titles,
    discover_candidate_relation_endpoints,
    discover_from_seasons,
    discover_mixed_titles,
    merge_discovered_titles,
    normalize_priority_relations,
)
from football_kg.logging_config import configure_logging
from football_kg.models.entity import Entity
from football_kg.models.evidence import Evidence
from football_kg.models.membership import ManagerSpell, RosterMembership
from football_kg.models.relation import Relation
from football_kg.nlp.pipeline import page_doc_cache_path, read_page_docs, write_page_docs
from football_kg.preprocessing.pipeline import (
    iter_preprocessed,
    preprocess_raw,
    read_preprocessed,
)
from football_kg.storage.export_graph import export_graph
from football_kg.storage.neo4j_client import initialize_schema, neo4j_driver
from football_kg.snapshot import accepted_graph, build_snapshot, validate_snapshot
from football_kg.storage.neo4j_importer import (
    ANALYTICS_CONTRACT_VERSION,
    import_graph,
    integrity_counts,
    sync_snapshot,
)
from football_kg.storage.parquet_store import read_table, write_table


app = typer.Typer(help="Evidence-first football knowledge graph; no LLM extraction.")
seeds_app = typer.Typer(help="Seed discovery")
crawl_app = typer.Typer(help="Source collection")
extract_app = typer.Typer(help="Structured and text extraction")
infer_app = typer.Typer(help="Controlled temporal inference")
export_app = typer.Typer(help="Graph export")
neo4j_app = typer.Typer(help="Neo4j schema and import")
analyze_app = typer.Typer(help="Offline/DB analysis")
evaluate_app = typer.Typer(help="Human annotation workflow")
demo_app = typer.Typer(help="Offline fixture demo")
snapshot_app = typer.Typer(help="Accepted graph snapshots and data contract")
app.add_typer(seeds_app, name="seeds")
app.add_typer(crawl_app, name="crawl")
app.add_typer(extract_app, name="extract")
app.add_typer(infer_app, name="infer")
app.add_typer(export_app, name="export")
app.add_typer(neo4j_app, name="neo4j")
app.add_typer(analyze_app, name="analyze")
app.add_typer(evaluate_app, name="evaluate")
app.add_typer(demo_app, name="demo")
app.add_typer(snapshot_app, name="snapshot")


CRAWL_BATCH_STATE = Path("outputs/metrics/crawl_batch.json")
BATCH_RELATION_GROWTH = Path("outputs/metrics/batch_relation_growth.json")


def _json_write(path: str | Path, value: object) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True), encoding="utf-8"
    )


def _json_read(path: str | Path) -> dict[str, object]:
    path = Path(path)
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _load_env(path: str | Path = ".env") -> None:
    env_path = Path(path)
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def _load_graph(
    directory: str | Path = "data/processed",
) -> tuple[list[Entity], list[Relation], list[Evidence]]:
    directory = Path(directory)
    nodes = read_table(directory / "nodes.parquet", Entity)
    edges = read_table(directory / "edges.parquet", Relation)
    evidence = read_table(directory / "evidence.parquet", Evidence)
    return nodes, edges, evidence


def _existing_processed_edges(path: str | Path = "data/processed/edges.parquet") -> list[Relation]:
    path = Path(path)
    return read_table(path, Relation) if path.exists() else []


@app.callback()
def root() -> None:
    configure_logging()
    _load_env()


@seeds_app.command("discover")
def discover_seeds(
    config: Path = typer.Option(Path("config/project.yaml"), exists=True),
    seed_file: Path = typer.Option(Path("config/seeds.yaml"), exists=True),
    limit: Optional[int] = typer.Option(None, min=1),
    output: Path = typer.Option(Path("data/interim/discovered_seeds.json")),
) -> None:
    settings = load_settings(config)
    with MediaWikiClient(
        api_url=settings.crawl.api_url,
        timeout_seconds=settings.crawl.timeout_seconds,
        retries=settings.crawl.retries,
        min_delay_seconds=settings.crawl.min_delay_seconds,
        maxlag_seconds=settings.crawl.maxlag_seconds,
    ) as client:
        rows = discover_from_seasons(client, seed_file, limit)
    _json_write(output, {"seeds": rows})
    typer.echo(f"Discovered {len(rows)} reviewable club candidates -> {output}")


@crawl_app.command("wikipedia")
def crawl_wikipedia(
    limit: Optional[int] = typer.Option(None, min=1, max=1000),
    resume: bool = typer.Option(True, "--resume/--no-resume"),
    force_refresh: bool = typer.Option(False),
    auto_discover: bool = typer.Option(
        False,
        "--auto-discover/--no-auto-discover",
        help="Build the next crawl frontier from configured discovery strategies",
    ),
    group: str = typer.Option("live_smoke", help="seeds.yaml group"),
    priority_relation: Optional[list[str]] = typer.Option(
        None,
        "--priority-relation",
        help=(
            "Repeat to target TACTICALLY_INFLUENCED_BY and/or CONFLICTED_WITH; "
            "requires --auto-discover"
        ),
    ),
    config: Path = typer.Option(Path("config/project.yaml"), exists=True),
    seed_file: Path = typer.Option(Path("config/seeds.yaml"), exists=True),
    output: Path = typer.Option(Path("data/raw/wikipedia")),
) -> None:
    settings = load_settings(config)
    try:
        priority_relations = normalize_priority_relations(priority_relation)
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--priority-relation") from exc
    if priority_relations and not auto_discover:
        raise typer.BadParameter(
            "--priority-relation requires --auto-discover",
            param_hint="--priority-relation",
        )
    if priority_relations and limit is None:
        raise typer.BadParameter(
            "--priority-relation requires --limit",
            param_hint="--priority-relation",
        )
    configured = configured_titles(seed_file, group)
    if not configured:
        raise typer.BadParameter(f"no titles in seed group {group}")
    completed_titles: set[str] = set()
    checkpoint_path = output / "checkpoint.json"
    if resume and checkpoint_path.exists():
        checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        completed_titles = set(checkpoint.get("completed", []))
    batch_state = start_crawl_batch(
        _existing_processed_edges(),
        requested_pages=limit or len(configured),
        pages_before=len(completed_titles),
    )
    _json_write(CRAWL_BATCH_STATE, batch_state)
    titles = list(configured)
    configured_count = len(configured)
    discovered_count = 0
    discovered_types = {
        "clubs": 0,
        "players": 0,
        "coaches": 0,
        "agents": 0,
        "relation_pages": 0,
        "candidate_endpoints": 0,
    }
    candidate_endpoint_rows: list[dict[str, str]] = []
    if priority_relations:
        nodes_path = Path("data/interim/nodes.parquet")
        candidates_path = Path("data/processed/candidates.parquet")
        if nodes_path.exists() and candidates_path.exists():
            candidate_endpoint_rows = discover_candidate_relation_endpoints(
                read_table(nodes_path, Entity),
                read_table(candidates_path, Relation),
                priority_relations,
                exclude_titles=completed_titles,
            )
    with MediaWikiClient(
        api_url=settings.crawl.api_url,
        timeout_seconds=settings.crawl.timeout_seconds,
        retries=settings.crawl.retries,
        min_delay_seconds=settings.crawl.min_delay_seconds,
        maxlag_seconds=settings.crawl.maxlag_seconds,
    ) as client:
        if auto_discover and limit:
            if candidate_endpoint_rows:
                human_endpoint_keys = {
                    title.casefold()
                    for title in client.filter_human_titles(
                        [row["title"] for row in candidate_endpoint_rows]
                    )
                }
                candidate_endpoint_rows = [
                    row
                    for row in candidate_endpoint_rows
                    if row["title"].casefold() in human_endpoint_keys
                ]
            titles, discovered_types = discover_mixed_titles(
                client,
                seed_file,
                configured,
                limit,
                exclude_titles=completed_titles,
                discovery_index_path=output / "discovered_links.json",
                priority_relations=priority_relations,
            )
            if candidate_endpoint_rows:
                titles = merge_discovered_titles(
                    [row["title"] for row in candidate_endpoint_rows],
                    [{"title": title} for title in titles],
                    limit,
                )
                discovered_types["candidate_endpoints"] = sum(
                    title.casefold() in {row["title"].casefold() for row in candidate_endpoint_rows}
                    for title in titles
                )
            configured_selected = sum(
                title.casefold() in {item.casefold() for item in configured} for title in titles
            )
            discovered_count = max(0, len(titles) - configured_selected)
        summary = crawl_titles(titles, client, output, limit, resume, force_refresh)
    summary["seeds"] = {
        "configured": configured_count,
        "discovered": discovered_count,
        "available": len(titles),
        "auto_discover": auto_discover,
        "types": discovered_types,
        "previously_completed": len(completed_titles),
        "new_batch": len(titles),
        "priority_relations": list(priority_relations),
    }
    summary["generated_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    batch_state = finish_crawl_batch(
        batch_state,
        pages_after=int(summary["active_files"]),
        new_pages=int(summary["new_pages"]),
        failed_pages=int(summary["failed"]),
    )
    _json_write(CRAWL_BATCH_STATE, batch_state)
    _json_write("outputs/metrics/crawl_summary.json", summary)
    typer.echo(
        "Crawl batch: "
        f"+{summary['new_pages']} new pages, {summary['failed']} failed, "
        f"{summary['active_files']} pages total. "
        "Process the snapshot to calculate relation growth."
    )
    if summary["failed"]:
        raise typer.Exit(code=2)


@app.command("preprocess")
def preprocess(
    input: Path = typer.Option(Path("data/raw/wikipedia"), exists=True),
    output: Path = typer.Option(Path("data/interim/pages.jsonl")),
) -> None:
    summary = preprocess_raw(input, output)
    _json_write("outputs/metrics/preprocess_summary.json", summary)
    typer.echo(json.dumps(summary))


@extract_app.command("structured")
def extract_structured(
    input: Path = typer.Option(Path("data/interim/pages.jsonl"), exists=True),
    output: Path = typer.Option(Path("data/interim")),
) -> None:
    pages = read_preprocessed(input)
    entities, evidence, relations = extract_structured_pages(pages)
    memberships, spells, temporal_evidence = extract_temporal_inputs(pages, entities)
    evidence.extend(temporal_evidence)
    write_table(entities, output / "nodes.parquet", model=Entity)
    write_table(evidence, output / "evidence.parquet", model=Evidence)
    write_table(relations, output / "structured_candidates.parquet", model=Relation)
    write_table(
        memberships,
        output / "roster_memberships.parquet",
        model=RosterMembership,
    )
    write_table(spells, output / "manager_spells.parquet", model=ManagerSpell)
    typer.echo(
        "Structured extraction: "
        f"{len(entities)} entities, {len(relations)} candidates, "
        f"{len(memberships)} roster memberships, {len(spells)} manager spells"
    )


@extract_app.command("text")
def extract_text(
    rules: Path = typer.Option(Path("config/rules"), exists=True),
    pages: Path = typer.Option(Path("data/interim/pages.jsonl"), exists=True),
    nodes: Path = typer.Option(Path("data/interim/nodes.parquet"), exists=True),
    output: Path = typer.Option(Path("data/interim/text_candidates.parquet")),
    cache: Path = typer.Option(Path("data/interim/spacy")),
) -> None:
    entities = read_table(nodes, Entity)
    extractor = TextRelationExtractor(entities, rules_dir=rules)
    relations: list[Relation] = []
    evidence: list[Evidence] = []
    cache_hits = 0
    cache_misses = 0
    for page in iter_preprocessed(pages):
        paragraphs: list[tuple[str, dict[str, object]]] = []
        for section in page.get("sections", []):
            for paragraph in section.get("paragraphs", []):
                paragraphs.append((str(paragraph), section))
        texts = [paragraph for paragraph, _ in paragraphs]
        cache_path = page_doc_cache_path(cache, page, extractor.nlp)
        docs = read_page_docs(cache_path, extractor.nlp, texts)
        if docs is None:
            cache_misses += 1
            docs = list(extractor.nlp.pipe(texts, batch_size=64))
            write_page_docs(cache_path, docs)
        else:
            cache_hits += 1
        for doc, (_, section) in zip(docs, paragraphs, strict=True):
            for sentence in doc.sents:
                found, items = extractor.extract(
                    sentence,
                    str(page.get("url")),
                    str(page.get("page_id")),
                    str(page.get("revision_id")),
                    str(section.get("heading")),
                    "wikipedia",
                    str(page.get("title")),
                    page.get("career", {}),
                )
                relations.extend(found)
                evidence.extend(items)
    write_table(relations, output, model=Relation)
    write_table(evidence, output.with_name("text_evidence.parquet"), model=Evidence)
    typer.echo(
        f"Text extraction: {len(relations)} candidates, "
        f"{cache_hits} spaCy cache hits, {cache_misses} misses"
    )


@infer_app.command("social")
def infer_social(
    memberships: Path = typer.Option(Path("data/interim/roster_memberships.parquet")),
    spells: Path = typer.Option(Path("data/interim/manager_spells.parquet")),
    output: Path = typer.Option(Path("data/interim/inferred_candidates.parquet")),
) -> None:
    roster = read_table(memberships, RosterMembership)
    managers = read_table(spells, ManagerSpell)
    relations = infer_teammates(roster) + infer_coached_players(managers, roster)
    write_table(relations, output, model=Relation)
    typer.echo(f"Temporal inference: {len(relations)} candidates")


@app.command("validate")
def validate(
    input_dir: Path = typer.Option(Path("data/interim")),
    output_dir: Path = typer.Option(Path("data/processed")),
) -> None:
    entities = read_table(input_dir / "nodes.parquet", Entity)
    evidence = list(read_table(input_dir / "evidence.parquet", Evidence))
    evidence.extend(read_table(input_dir / "text_evidence.parquet", Evidence))
    relations: list[Relation] = []
    for filename in (
        "structured_candidates.parquet",
        "text_candidates.parquet",
        "inferred_candidates.parquet",
    ):
        relations.extend(read_table(input_dir / filename, Relation))
    relations = deduplicate_relations(relations)
    edges = accepted_relations(relations)
    unique_evidence = {row.evidence_id: row for row in evidence}
    report = validate_graph(entities, edges, list(unique_evidence.values()))
    _json_write("outputs/metrics/validation_summary.json", report)
    if not report["valid"]:
        typer.echo(json.dumps(report, indent=2))
        raise typer.Exit(code=2)
    output_dir.mkdir(parents=True, exist_ok=True)
    export_graph(entities, edges, list(unique_evidence.values()), output_dir, ("parquet",))
    write_table(relations, output_dir / "candidates.parquet", model=Relation)
    export_evidence_review(
        entities,
        relations,
        list(unique_evidence.values()),
        output_dir,
    )
    batch_state = _json_read(CRAWL_BATCH_STATE)
    growth = calculate_relation_growth(batch_state, edges)
    if growth is not None:
        _json_write(BATCH_RELATION_GROWTH, growth)
        batch_state["status"] = "processed"
        batch_state["processed_at"] = growth["completed_at"]
        _json_write(CRAWL_BATCH_STATE, batch_state)
        typer.echo(
            "Relation growth: "
            f"+{growth['new_relations']} new, -{growth['removed_relations']} removed, "
            f"net {int(growth['net_change']):+d}, {growth['current_relations']} total"
        )
    typer.echo(f"Validated {len(edges)} accepted/reviewed edges")


@export_app.command("graph")
def export_graph_command(
    format: str = typer.Option("parquet", "--format"),
    input_dir: Path = typer.Option(Path("data/processed")),
    output_dir: Optional[Path] = typer.Option(None),
) -> None:
    if format not in {"parquet", "csv"}:
        raise typer.BadParameter("format must be parquet or csv")
    entities, edges, evidence = _load_graph(input_dir)
    destination = output_dir or input_dir
    written = export_graph(entities, edges, evidence, destination, (format,))
    candidates = read_table(input_dir / "candidates.parquet", Relation) or edges
    written.extend(
        export_evidence_review(
            entities,
            candidates,
            evidence,
            destination,
            (format,),
        )
    )
    typer.echo("\n".join(str(path) for path in written))


@neo4j_app.command("init")
def neo4j_init() -> None:
    with neo4j_driver() as driver:
        initialize_schema(driver)
    typer.echo("Neo4j constraints and indexes initialized")


@neo4j_app.command("import")
def neo4j_import(
    batch_size: int = typer.Option(500, min=1),
    input_dir: Path = typer.Option(Path("data/processed")),
    replace: bool = typer.Option(False, "--replace/--merge"),
) -> None:
    entities, edges, evidence, _ = accepted_graph(input_dir)
    with neo4j_driver() as driver:
        initialize_schema(driver)
        summary = import_graph(
            driver,
            entities,
            edges,
            batch_size,
            replace=replace,
            evidence=evidence,
        )
        summary["integrity"] = integrity_counts(driver)
    typer.echo(json.dumps(summary, indent=2))


@neo4j_app.command("sync")
def neo4j_sync(
    snapshot_path: Path = typer.Option(Path("data/snapshots"), "--snapshot-path"),
    batch_size: int = typer.Option(500, min=1),
    replace: bool = typer.Option(True, "--replace/--merge"),
) -> None:
    """Synchronize one validated snapshot and its analytics into Neo4j."""
    snapshot = validate_snapshot(snapshot_path)
    analytics, _ = load_node_metrics(snapshot_path)
    with neo4j_driver() as driver:
        current = integrity_counts(driver)
        if (
            current.get("active_snapshot_id") == snapshot.manifest.snapshot_id
            and current.get("analytics_contract_version")
            == ANALYTICS_CONTRACT_VERSION
            and current.get("analytics_node_metrics_sha256")
            == analytics.node_metrics_sha256
            and not replace
        ):
            typer.echo(
                json.dumps(
                    {
                        "snapshot_id": snapshot.manifest.snapshot_id,
                        "status": "already_synced",
                        "integrity": current,
                    },
                    indent=2,
                )
            )
            return
        initialize_schema(driver)
        summary = sync_snapshot(
            driver,
            snapshot_path,
            batch_size=batch_size,
            replace=replace,
        )
        summary["integrity"] = integrity_counts(driver)
    typer.echo(json.dumps(summary, indent=2))


@snapshot_app.command("build")
def snapshot_build(
    input_dir: Path = typer.Option(Path("data/processed"), "--input-dir"),
    output_dir: Path = typer.Option(Path("data/snapshots"), "--output-dir"),
) -> None:
    manifest = build_snapshot(input_dir, output_dir)
    typer.echo(json.dumps(manifest.model_dump(mode="json"), indent=2))


@snapshot_app.command("validate")
def snapshot_validate(
    snapshot_path: Path = typer.Option(Path("data/snapshots"), "--snapshot-path"),
) -> None:
    snapshot = validate_snapshot(snapshot_path)
    typer.echo(json.dumps(snapshot.manifest.model_dump(mode="json"), indent=2))


@analyze_app.command("stats")
def analyze_stats(
    input_dir: Path = typer.Option(Path("data/processed")),
    output_dir: Path = typer.Option(Path("outputs/metrics")),
) -> None:
    entities, edges, _ = _load_graph(input_dir)
    candidates = read_table(input_dir / "candidates.parquet", Relation) or edges
    summary = build_graph_summary(entities, edges)
    _json_write(output_dir / "graph_summary.json", summary)
    write_table(entity_summary(entities), output_dir / "entity_summary.csv")
    write_table(relation_summary(candidates, edges), output_dir / "relation_summary.csv")
    write_table(
        source_summary(edges),
        output_dir / "source_summary.csv",
        columns=("source_url", "edges"),
    )
    write_table(
        temporal_summary(edges),
        output_dir / "temporal_summary.csv",
        columns=("relation_type", "period", "temporal_granularity", "edges"),
    )
    export_count_plots(entities, edges, "outputs/plots")
    typer.echo(json.dumps(summary, indent=2))


@analyze_app.command("batch")
def analyze_batch(
    snapshot_path: Path = typer.Option(Path("data/snapshots"), "--snapshot-path"),
    seed: int = typer.Option(42),
    resolution: float = typer.Option(1.0, min=0.01),
) -> None:
    """Precompute unweighted node analytics for one immutable snapshot."""
    manifest = run_analytics_batch(snapshot_path, seed=seed, resolution=resolution)
    typer.echo(json.dumps(manifest.model_dump(mode="json"), indent=2))


@evaluate_app.command("sample")
def evaluate_sample(
    target: int = typer.Option(200, min=1),
    seed: int = typer.Option(42),
    input: Path = typer.Option(Path("data/processed/candidates.parquet"), exists=True),
    evidence: Path = typer.Option(Path("data/processed/evidence.parquet"), exists=True),
    output: Path = typer.Option(Path("outputs/annotations/to_review.csv")),
) -> None:
    candidates = read_table(input, Relation)
    evidence_rows = read_table(evidence, Evidence)
    sentences = {row.evidence_id: row.sentence for row in evidence_rows}
    rows = annotation_rows(stratified_sample(candidates, target, seed), sentences)
    write_table(rows, output)
    typer.echo(f"Wrote {len(rows)} annotation rows -> {output}")


@evaluate_app.command("score")
def evaluate_score(
    annotations: Path = typer.Option(..., exists=True),
    uncertain_as_error: bool = typer.Option(True, "--uncertain-as-error/--exclude-uncertain"),
    output: Path = typer.Option(Path("outputs/metrics/annotation_summary.json")),
) -> None:
    report = score_annotations(read_annotations(annotations), uncertain_as_error)
    _json_write(output, report)
    typer.echo(json.dumps(report, indent=2))


@evaluate_app.command("metrics")
def evaluate_metrics(
    gold_relations: Path = typer.Option(..., exists=True),
    predicted_relations: Path = typer.Option(..., exists=True),
    gold_ner: Optional[Path] = typer.Option(None, exists=True),
    predicted_ner: Optional[Path] = typer.Option(None, exists=True),
    entity_links: Optional[Path] = typer.Option(None, exists=True),
    snapshot_path: Path = typer.Option(Path("data/snapshots")),
    output_dir: Path = typer.Option(Path("outputs/evaluation")),
) -> None:
    """Score exhaustive gold data and validate the accepted graph schema."""
    if (gold_ner is None) != (predicted_ner is None):
        raise typer.BadParameter("--gold-ner and --predicted-ner must be supplied together")
    relation_report = relation_extraction_metrics(
        read_csv(gold_relations), read_csv(predicted_relations)
    )
    snapshot = validate_snapshot(snapshot_path)
    report: dict[str, object] = {
        "evaluation_scope_note": (
            "Gold and predictions must cover the same documents/pages. "
            "Recall is invalid when scopes differ."
        ),
        "relation_extraction": relation_report,
        "schema_quality": schema_quality_metrics(
            snapshot.entities, snapshot.relations, snapshot.evidence
        ),
    }
    if gold_ner and predicted_ner:
        report["ner"] = ner_metrics(read_csv(gold_ner), read_csv(predicted_ner))
    if entity_links:
        report["entity_linking"] = entity_linking_metrics(read_csv(entity_links))
    output_dir.mkdir(parents=True, exist_ok=True)
    _json_write(output_dir / "quality_report.json", report)
    per_type_frame(relation_report).to_csv(
        output_dir / "relation_metrics.csv", index=False, encoding="utf-8-sig"
    )
    typer.echo(json.dumps(report, indent=2, ensure_ascii=False))


@demo_app.command("fixture")
def demo_fixture(
    fixture: Path = typer.Option(Path("tests/fixtures/offline_demo.json"), exists=True),
    output: Path = typer.Option(Path("outputs/demo")),
) -> None:
    summary = run_fixture_demo(fixture, output)
    typer.echo(json.dumps(summary, indent=2))


if __name__ == "__main__":
    app()
