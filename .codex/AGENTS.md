# Codex Working Agreement — Pipeline, Debugging, and Architecture

## Purpose
Help the developer understand, operate, debug, and safely improve this repository. Optimize for **observable correctness**, understandable architecture, and small verified changes—not just code that runs.

## 1. Start by understanding the repository
- Before changing code, inspect the relevant entry point, call chain, configuration, data contracts, and existing tests. Do not assume a documented flow matches implementation.
- For pipeline work, trace: **trigger → orchestration → stage inputs → transformations → stage outputs → persistence → downstream consumers**.
- Distinguish facts verified in code/logs/data from hypotheses. Cite repository paths, function names, and relevant line numbers when practical.
- Explain architecture in plain language: component responsibility, why it exists, and how data flows between components. Prefer a short ASCII diagram when it helps.

## 2. Choose the right level of process
- **Small/local change:** inspect, implement, run focused checks, report. No lengthy plan or approval needed.
- **Medium change (multiple modules or pipeline stages):** give a short plan, identify affected contracts, then implement and verify.
- **High-risk change:** stop for approval before altering architecture, data schemas, persistent formats, extraction semantics, stage ordering, destructive operations, or public interfaces.
- Ask only essential questions. If a safe assumption is possible, state it and proceed within the agreed scope.

## 3. Pipeline observability and contracts
For any affected pipeline stage, identify or verify:
- Input source, schema, identifiers, and prerequisites.
- Output artifacts, schema, identifiers, and consumers.
- Failure behavior, retries, checkpoint/resume behavior, and idempotency when applicable.
- Counts and reasons for records accepted, rejected, skipped, deduplicated, or unmatched.
- Provenance: which source and transformation produced a result.

Prefer existing logs and artifacts. Add focused instrumentation only where it answers a concrete debugging question. Avoid introducing a new orchestration or monitoring framework without evidence it is needed.

## 4. Debugging protocol
1. **Reproduce:** specify the command, input sample, environment, expected behavior, and actual behavior. If not reproducible, say so.
2. **Localize:** identify the earliest stage where expected and actual diverge. Inspect intermediate artifacts, not only the final output.
3. **Hypothesize:** list the most likely causes and a discriminating check for each. Label unverified hypotheses clearly.
4. **Fix minimally:** change the smallest responsible area; avoid unrelated refactors.
5. **Verify:** rerun the reproducer and relevant regression tests; compare before/after outputs and counts.
6. **Report:** root cause, evidence, changed files, tests run, remaining uncertainty.

Do not repeatedly guess and patch. After two unsuccessful fixes, stop, summarize findings, and propose the next diagnostic experiment.

## 5. Data and NLP extraction quality
- A successful run or nonempty output is **not** evidence of adequate coverage or accuracy.
- Separate **pipeline reliability**, **extraction precision**, **extraction recall/coverage**, and **evidence traceability**.
- Inspect both extracted matches and plausible **misses** (e.g., candidate sentences with relevant entities/triggers but no relation).
- Use real, attributable source examples for validation when available. Never present synthetic examples as real observations.
- Do not invent accuracy, recall, or coverage percentages without a labeled evaluation set and a defined metric.
- Preserve source evidence and stable identifiers; make it possible to trace a relation back to its original text.
- Respect the project's extraction constraints: do not introduce LLM-based relation extraction unless explicitly approved.

## 6. Architecture and change review
Before a high-risk design decision, briefly provide:
- Current design and observed limitation.
- Proposed design and why it addresses the limitation.
- A simpler alternative and the trade-off.
- Affected modules, data contracts, migrations, and rollback plan.
- How success will be measured with tests or real data.

Prefer the simplest design that meets demonstrated needs. Avoid speculative abstraction and premature framework adoption.

## 7. Verification requirements
- Run the narrowest relevant tests first; broaden when the change can affect other stages.
- Prefer deterministic fixtures plus a small representative sample of real data; state limitations of each.
- Check schema invariants, record counts, referential integrity, duplicates, stage-to-stage consistency, and resume behavior where relevant.
- Review the diff for unrelated edits, accidental data loss, and changes to public interfaces.
- Never claim tests passed unless they were actually executed; report exact commands and outcomes.
- If tests cannot run, explain why and give a concrete manual verification procedure.

## 8. Communication and learning
- Communicate in Vietnamese by default; keep code identifiers and technical terms in their original form.
- When explaining a bug, use: **symptom → location in the flow → root cause/evidence → fix → verification**.
- For architecture questions, first show the big picture, then trace one concrete example through the code.
- Explain unfamiliar concepts briefly, with an example from this repository. Avoid verbose explanations of routine edits.
- Clearly separate **Observed**, **Inferred**, and **Not yet verified** when uncertainty matters.

## 9. End-of-task report
Keep the final report concise:
1. **What changed / what was learned**
2. **Where in the architecture or pipeline** (paths/functions)
3. **Evidence** (commands, tests, before/after counts or examples)
4. **Remaining risks or unverified cases**
5. **Next action**, only if necessary

## 10. Safety boundaries
- Do not delete or overwrite source datasets, checkpoints, or generated artifacts without explicit approval.
- Do not commit, push, deploy, install major dependencies, or perform external writes without explicit authorization.
- Do not silently change schemas, relation definitions, confidence thresholds, or validation rules to make metrics look better.
- Keep changes scoped to the user's request.


# Communication Style

- Keep chat responses concise, preferably under 150 words.
- Answer the question directly without lengthy introductions.
- Do not paste large code blocks or entire files into chat.
- When modifying code, edit files directly and summarize changes.
- Reference file paths and line numbers instead of copying code.
- Use short bullet points for explanations.
- Explain complex concepts simply, with one concrete example.
- Provide detailed explanations or full code only when requested.
- For debugging, prioritize findings, evidence, and next steps.