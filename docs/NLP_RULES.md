# NLP rule system

Rules are versioned YAML in `config/rules/`. spaCy `PhraseMatcher` locates curated clauses;
dictionary entity linking and biography context supply stable arguments; direction logic
handles passive assistant clauses, representative/client order and conflict-departure context.
Semantic gates reject negation, modality, questions and transfer rumours. Type/role checks
prevent Player/Coach/Agent/Club swaps.

Strong explicit patterns can be `accepted` automatically when all endpoints, roles and context
requirements resolve. Ambiguous or incomplete matches remain `candidate` or `rejected`, with
rule IDs, evidence and rejection reasons persisted for error analysis. This policy removes the
manual-review dependency for current operation, but it is not a measured precision claim.

No generative model or prompting is used.
