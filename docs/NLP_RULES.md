# NLP rule system

Rules are versioned YAML in `config/rules/`. spaCy `PhraseMatcher` locates curated clause
patterns; dictionary entity linking supplies stable arguments; dependency-aware direction
logic handles passive assistant clauses. Semantic gates reject negation, modality, questions
and transfer rumours. Type/role checks prevent Player/Coach/Club swaps.

The three abstract/rare relations remain `candidate` until manual review. YAML pattern IDs,
evidence spans and rejection reasons are persisted for error analysis. No generative model or
prompting is used.

