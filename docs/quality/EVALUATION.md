# Evaluation protocol

Sample candidates stratified by relation type (target 20/type where available), using a fixed
seed. Two reviewers should independently label an overlap and adjudicate against the URL.
Labels are `correct`, `incorrect`, `uncertain`; policy for uncertainty is chosen before scores.

Report per-type precision, micro precision, macro precision and Wilson 95% interval. A recall
or F1 claim requires a separate corpus where annotators marked every present relation, not
merely system candidates. Fixture expectations are unit tests, not empirical accuracy.

## Full metric report

After creating exhaustive gold and prediction files for the same pages, run:

```powershell
python -m football_kg.cli evaluate metrics `
  --gold-relations data/evaluation/gold_relations.csv `
  --predicted-relations data/evaluation/predicted_relations.csv
```

Optional `--gold-ner`, `--predicted-ner`, and `--entity-links` inputs add exact-span NER and
entity-linking scores. Templates live in `data/evaluation`. The command writes
`outputs/evaluation/quality_report.json` and `relation_metrics.csv`. Gold and predictions must
cover exactly the same pages; otherwise recall and F1 are not valid.


## Quick precision gold (`scripts/gold_precision.py`)

`python scripts/gold_precision.py sample` writes `data/evaluation/gold_precision.csv`: 30 edges
from each relation type with at least 1,000 edges, 20 from each smaller type, or every edge when
a type has fewer (seed 42). Open the `source_url`, then fill in:

| Column | Values |
|---|---|
| `label` | `correct`: the source supports this relation, between these two entities, in this direction, for this period. `incorrect`: any part is wrong. `uncertain`: the source neither supports nor contradicts it. |
| `error_type` | Fill in only for `incorrect` rows: `wrong_entity`, `wrong_direction`, `wrong_time`, `not_supported`, `other`. |
| `reviewer`, `reason` | Your initials and one short phrase. |

For `infobox` rows, check the infobox career table. For `TEAMMATE_OF`, check that both players
appear in the season squad shown in `context_club` and `time`. The LLM verdict is hidden on
purpose: the report measures how well gpt-4o-mini agrees with the human labels, and that
measurement is only valid if the human labels without seeing the LLM verdict.

`python scripts/gold_precision.py report` writes `outputs/evaluation/gold_precision_report.json`:
per-type and per-method precision with Wilson 95% intervals, micro precision weighted by each
type's share of the graph, error types, and the LLM judge's agreement with the human labels
(accuracy and Cohen's kappa).
