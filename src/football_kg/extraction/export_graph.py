from pathlib import Path

from football_kg.models.entity import Entity
from football_kg.models.evidence import Evidence
from football_kg.models.relation import Relation
from football_kg.storage.parquet_store import write_table


def export_graph(
    entities: list[Entity],
    relations: list[Relation],
    evidence: list[Evidence],
    output_dir: str | Path,
    formats: tuple[str, ...] = ("parquet", "csv"),
) -> list[Path]:
    output_dir = Path(output_dir)
    written: list[Path] = []
    for suffix in formats:
        written.extend(
            [
                write_table(entities, output_dir / f"nodes.{suffix}", model=Entity),
                write_table(relations, output_dir / f"edges.{suffix}", model=Relation),
                write_table(evidence, output_dir / f"evidence.{suffix}", model=Evidence),
            ]
        )
    return written
