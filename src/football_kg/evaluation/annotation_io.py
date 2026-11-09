from pathlib import Path

import pandas as pd


REQUIRED_COLUMNS = {
    "candidate_id",
    "relation_type",
    "head",
    "tail",
    "evidence_sentence",
    "source_url",
    "label",
    "reviewer",
    "reason",
}


def read_annotations(path: str | Path) -> pd.DataFrame:
    frame = pd.read_csv(path, keep_default_na=False)
    missing = REQUIRED_COLUMNS - set(frame.columns)
    if missing:
        raise ValueError(f"annotation file missing columns: {sorted(missing)}")
    invalid = set(frame["label"]) - {"", "correct", "incorrect", "uncertain"}
    if invalid:
        raise ValueError(f"invalid labels: {sorted(invalid)}")
    return frame

