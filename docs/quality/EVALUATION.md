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

