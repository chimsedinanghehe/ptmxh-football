# Data dictionary

## `nodes`

`entity_id` is `wd:QID`, then `enwiki:pageid`, then a stable `unresolved:hash`. Person roles
are `player`, `coach`, `agent`; clubs use `club`. Names are not unique identifiers.

Profile columns (snapshot contract 1.1.0) come from the entity's own Wikipedia infobox at
`profile_revision_id` (page `profile_page_id`). They are empty when the page has no infobox
row for them, and both provenance columns are set whenever any profile column is.

- Person: `full_name`, `birth_date`, `birth_place`, `death_date`, `death_place`, `height_cm`,
  `positions` (list, infobox wording).
- Club: `full_name`, `nicknames` (list), `founded`, `ground`, `capacity`.
- Dates are `YYYY`, `YYYY-MM` or `YYYY-MM-DD`; the length is the precision. Approximate dates
  ("c. 1890") are not recorded. A missing `death_date` does not mean the person is alive.
- Time-varying infobox rows (current team, league, chairman, manager) are not stored.
  `nicknames` are not aliases and do not feed entity linking.

Snapshots written under contract 1.0.0 lack these columns. They still validate, with their
original ids, so they can be re-activated for rollback.

## `edges`

`edge_id` is SHA-256 of canonical relation type, ordered endpoints, context and event/spell.
`context_club_id` stores a destination/event club when it is not the main target;
`context_person_id` stores the third person involved in a conflict-departure event. All edges
carry method, rule IDs, verification/confidence labels, evidence/source lists and temporal
precision. Internal time intervals are half-open `[start,end)`.

## `evidence`

Stable evidence ID, source/page/revision, section, short sentence/span, retrieval timestamp,
source type/license and extractor version. Derived edges additionally reference membership
or managerial-spell IDs.
