import math

import pandas as pd


def wilson_interval(successes: int, total: int, z: float = 1.96) -> tuple[float, float] | None:
    if total == 0:
        return None
    proportion = successes / total
    denominator = 1 + z * z / total
    centre = (proportion + z * z / (2 * total)) / denominator
    margin = z * math.sqrt(
        (proportion * (1 - proportion) + z * z / (4 * total)) / total
    ) / denominator
    return max(0.0, centre - margin), min(1.0, centre + margin)


def score_annotations(frame: pd.DataFrame, uncertain_as_error: bool = True) -> dict[str, object]:
    labelled = frame[frame["label"].isin(["correct", "incorrect", "uncertain"])].copy()
    evaluated = labelled if uncertain_as_error else labelled[labelled["label"] != "uncertain"]
    successes = int((evaluated["label"] == "correct").sum())
    total = len(evaluated)
    per_type = {}
    for relation_type, group in evaluated.groupby("relation_type"):
        per_type[relation_type] = {
            "correct": int((group["label"] == "correct").sum()),
            "evaluated": len(group),
            "precision": float((group["label"] == "correct").mean()),
        }
    macro = sum(item["precision"] for item in per_type.values()) / len(per_type) if per_type else None
    interval = wilson_interval(successes, total)
    return {
        "labelled": len(labelled),
        "evaluated": total,
        "uncertain": int((labelled["label"] == "uncertain").sum()),
        "uncertain_policy": "count_as_error" if uncertain_as_error else "exclude",
        "micro_precision": successes / total if total else None,
        "macro_precision": macro,
        "wilson_95": list(interval) if interval else None,
        "per_type": per_type,
        "recall": None,
        "recall_note": "Recall requires an independently exhaustively annotated corpus.",
    }
