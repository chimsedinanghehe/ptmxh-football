# Data dictionary

## `nodes`

`entity_id` is `wd:QID`, then `enwiki:pageid`, then a stable `unresolved:hash`. Person roles
are `player`, `coach`, `agent`; clubs use `club`. Names are not unique identifiers.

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
