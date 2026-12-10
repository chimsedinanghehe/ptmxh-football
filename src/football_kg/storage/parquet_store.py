import json
from pathlib import Path
from typing import Any, Iterable, TypeVar

import pandas as pd
from pandas.api.types import is_scalar
from pydantic import BaseModel


T = TypeVar("T", bound=BaseModel)
LIST_COLUMNS = {
    "aliases",
    "roles",
    "seasons",
    "rule_ids",
    "evidence_refs",
    "source_urls",
    "derived_from",
    "positions",
    "nicknames",
}


def _records(rows: Iterable[BaseModel | dict[str, Any]]) -> list[dict[str, Any]]:
    result = []
    for row in rows:
        result.append(row.model_dump(mode="json") if isinstance(row, BaseModel) else dict(row))
    return result


def write_table(
    rows: Iterable[BaseModel | dict[str, Any]],
    path: str | Path,
    *,
    model: type[BaseModel] | None = None,
    columns: Iterable[str] | None = None,
) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    records = _records(rows)
    if model is not None and columns is not None:
        raise ValueError("provide model or columns, not both")
    empty_columns = list(model.model_fields) if model is not None else list(columns or [])
    frame = pd.DataFrame(records, columns=empty_columns or None)
    if path.suffix == ".parquet":
        frame.to_parquet(path, index=False)
    elif path.suffix == ".csv":
        for column in LIST_COLUMNS & set(frame.columns):
            frame[column] = frame[column].apply(
                lambda value: json.dumps(value, ensure_ascii=False)
                if isinstance(value, (list, dict))
                else value
            )
        frame.to_csv(path, index=False, encoding="utf-8")
    elif path.suffix in {".jsonl", ".ndjson"}:
        with path.open("w", encoding="utf-8") as handle:
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    else:
        raise ValueError(f"unsupported table format: {path.suffix}")
    return path


def _normalize_parquet_value(value: Any) -> Any:
    """Convert Arrow/Pandas values into plain Python values for Pydantic."""
    if isinstance(value, dict):
        return value
    if not is_scalar(value):
        if hasattr(value, "tolist"):
            return value.tolist()
        if isinstance(value, tuple):
            return list(value)
        return value
    return None if pd.isna(value) else value


def read_table(path: str | Path, model: type[T] | None = None) -> list[T] | list[dict[str, Any]]:
    path = Path(path)
    if not path.exists():
        return []
    if path.suffix == ".parquet":
        frame = pd.read_parquet(path)
        records = frame.to_dict("records")
        for record in records:
            for key, value in list(record.items()):
                record[key] = _normalize_parquet_value(value)
    elif path.suffix == ".csv":
        frame = pd.read_csv(path, keep_default_na=False)
        records = frame.to_dict("records")
        for record in records:
            for column in LIST_COLUMNS & set(record):
                value = record[column]
                if isinstance(value, str) and value.startswith(("[", "{")):
                    record[column] = json.loads(value)
            for key, value in list(record.items()):
                if value == "":
                    record[key] = None
    elif path.suffix in {".jsonl", ".ndjson"}:
        with path.open("r", encoding="utf-8") as handle:
            records = [json.loads(line) for line in handle if line.strip()]
    else:
        raise ValueError(f"unsupported table format: {path.suffix}")
    if model:
        return [model.model_validate(record) for record in records]
    return records
