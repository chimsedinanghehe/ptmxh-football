# PageRank snapshot repair

- [x] 1. Reproduce it yourself on the matching surface via the driver skill. Both live prompts and the P0 baseline reproduced the old ranking and floor tie.
- [x] 2. Binary-search the cause. The directed projection reproduced all stored scores exactly. Every minimum-score node had zero in-degree. The undirected prototype left only isolates at the minimum.
- [x] 3. Plan the fix. Focused fix in the analytics batch with the same input/output models and an executable regression check. Preserve the live snapshot's existing community partition when refreshing PageRank.
- [x] 4. Verify on the same surface. The snapshot and Neo4j scores agree for all 3,540 entities. Chrome rendered the expected chat answers using the fresh API on port 8001. P0 passed 8/8 on that API. Pytest reported 344 passed, 200 skipped and the pre-existing passive ASSISTANT_TO extraction failure. The API already running on port 8000 retains its old in-memory scores because the process stop was rejected.
- [ ] 5. Stage the commits so the failing repro lands before the fix in git history. skip: the user explicitly requested no commits. Ran the regression check red before changing production code.
- [ ] 6. Run Opening a PR. skip: the user requested a local change and no commits.
