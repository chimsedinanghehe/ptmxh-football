import pandas as pd

from football_kg.models.entity import Entity
from football_kg.models.relation import Relation
from football_kg.storage.parquet_store import read_table, write_table


def test_parquet_and_csv_round_trip_lists(tmp_path) -> None:
    row = Entity(
        entity_id="fixture:one",
        entity_type="Person",
        name="One",
        aliases=["Uno"],
        roles=["player"],
    )
    for suffix in ("parquet", "csv"):
        path = tmp_path / f"nodes.{suffix}"
        write_table([row], path)
        loaded = read_table(path, Entity)
        assert loaded == [row]


def test_parquet_round_trip_empty_and_multiple_list_values(tmp_path) -> None:
    row = Entity(
        entity_id="fixture:list-shapes",
        entity_type="Person",
        name="List Shapes",
        aliases=[],
        roles=["player", "coach"],
    )
    path = tmp_path / "nodes.parquet"

    write_table([row], path)

    assert read_table(path, Entity) == [row]


def test_empty_model_table_preserves_schema_in_parquet_and_csv(tmp_path) -> None:
    for suffix in ("parquet", "csv"):
        path = tmp_path / f"edges.{suffix}"
        write_table([], path, model=Relation)

        frame = pd.read_parquet(path) if suffix == "parquet" else pd.read_csv(path)
        assert frame.empty
        assert {"edge_id", "source_id", "target_id", "relation_type"}.issubset(frame.columns)


def test_empty_mapping_table_preserves_explicit_columns(tmp_path) -> None:
    path = tmp_path / "summary.csv"

    write_table([], path, columns=("source_url", "edges"))

    assert list(pd.read_csv(path).columns) == ["source_url", "edges"]
