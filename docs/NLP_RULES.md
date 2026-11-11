# NLP rule system

Rules are versioned YAML in `config/rules/`. Exact phrases provide a tokenizer-only fallback;
with `en_core_web_sm`, spaCy `Matcher` applies configured lemmas and `DependencyMatcher`
applies dependency trigger/context gates. Dictionary entity linking and biography context supply stable arguments; direction logic
handles passive assistant clauses, representative/client order and conflict-departure context.
Semantic gates reject negation, modality, questions and transfer rumours. Type/role checks
prevent Player/Coach/Agent/Club swaps.

Strong explicit patterns can be `accepted` automatically when all endpoints, roles and context
requirements resolve. Ambiguous or incomplete matches remain `candidate` or `rejected`, with
rule IDs, evidence and rejection reasons persisted for error analysis. This policy removes the
manual-review dependency for current operation, but it is not a measured precision claim.

No generative model or prompting is used.
