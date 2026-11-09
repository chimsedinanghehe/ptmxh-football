# Evaluation protocol

Sample candidates stratified by relation type (target 20/type where available), using a fixed
seed. Two reviewers should independently label an overlap and adjudicate against the URL.
Labels are `correct`, `incorrect`, `uncertain`; policy for uncertainty is chosen before scores.

Report per-type precision, micro precision, macro precision and Wilson 95% interval. A recall
or F1 claim requires a separate corpus where annotators marked every present relation, not
merely system candidates. Fixture expectations are unit tests, not empirical accuracy.

