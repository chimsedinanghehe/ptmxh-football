# P0 chatbot fixes — Bug fix playbook

- [x] 1. Reproduce it yourself on the matching surface via the driver skill. → `outputs/chat_tests/p0_repro.py` on live API (snapshot 44f8ed7df757859b).
- [x] 2. Binary-search the cause. → in-process classifier probes (scratchpad plan_probe.py, temp_probe.py, turn_probe.py). Root causes: classifier fields not grounded in the user's words; no conflicts intent; PageRank floor tie; LLM rewriting deterministic lists; sampling temperature (6/6 distinct classifier outputs at default temp, 1/6 at temp 0).
- [x] 3. Plan the fix. Focused-fix exception (one subsystem, no interface change). First four fixes delegated to one bug-fix subagent; follow-up grounding fixes done by lead.
- [x] 4. Verify on the same surface. p0_repro 8/8 on final backend; round1/round2 diffed against base_r1/base_r2.jsonl (after_r1/after_r2.jsonl). Full suite 115 failed (pre-existing, confirmed on stash) / 550 passed.
- [ ] 5. skip: user has not asked for commits.
- [ ] 6. skip: user has not asked for a PR.

Remaining (not P0, out of scope): free-form LLM writer can still invent facts (c5#2 "Rivlado là ai?" birth date, conv_B#5 "26.541 đỉnh"); multi-turn entity memory (P1 #14); yes/no "không thấy cạnh" answered as "không đủ dữ liệu" (c1#3); c4#2 in-conversation relation_counts now insufficient.

## Round 3 (user's Enciso conversation, 2026-12-08)
- [x] Reproduce: outputs/chat_tests/user_enciso.json replayed live
- [x] Root causes: classifier keeps topic/entities from earlier turns; schema rejected valid outputs (entities missing, >3 exclusions); list fallback unlabeled; analytics writer cited "[0]"
- [x] Fix: user's words win (relation, metric, analytics topic, names in message, pronoun referent, "X là ai", goal stats); labeled list; deterministic node/edge counts
- [x] Tests: 19 new cases; full suite 344 passed, only pre-existing test_rule_matcher failure
- [x] Live: p0_repro 8/8; Enciso conv 4/4 sensible except PageRank data
- Remaining: PageRank floor (Enciso top), "Hai HLV này" pair memory, "Nguồn số 1" after a path answer asks back, free-form writer can still invent text
