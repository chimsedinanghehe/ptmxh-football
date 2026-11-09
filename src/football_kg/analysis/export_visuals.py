from collections import Counter
from pathlib import Path

import matplotlib.pyplot as plt

from football_kg.models.entity import Entity
from football_kg.models.relation import Relation


def export_count_plots(
    entities: list[Entity], relations: list[Relation], output_dir: str | Path
) -> list[Path]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name, values in (
        ("entities_by_type", Counter(str(row.entity_type) for row in entities)),
        ("edges_by_relation", Counter(str(row.relation_type) for row in relations)),
    ):
        figure, axis = plt.subplots(figsize=(10, 5))
        axis.bar(list(values), list(values.values()))
        axis.set_title(name.replace("_", " ").title())
        axis.tick_params(axis="x", rotation=45)
        figure.tight_layout()
        path = output_dir / f"{name}.png"
        figure.savefig(path, dpi=150)
        plt.close(figure)
        written.append(path)
    return written

