from collections import Counter

import pandas as pd


def summarize_errors(frame: pd.DataFrame) -> list[dict[str, object]]:
    errors = frame[frame["label"].isin(["incorrect", "uncertain"])]
    counts = Counter(zip(errors["relation_type"], errors["reason"]))
    return [
        {"relation_type": relation, "reason": reason, "count": count}
        for (relation, reason), count in counts.most_common()
    ]

