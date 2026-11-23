CREATE CONSTRAINT entity_id_unique IF NOT EXISTS
FOR (e:Entity) REQUIRE e.entity_id IS UNIQUE;

CREATE CONSTRAINT evidence_id_unique IF NOT EXISTS
FOR (e:Evidence) REQUIRE e.evidence_id IS UNIQUE;

CREATE CONSTRAINT snapshot_id_unique IF NOT EXISTS
FOR (s:GraphSnapshot) REQUIRE s.snapshot_id IS UNIQUE;

CREATE INDEX person_name_idx IF NOT EXISTS
FOR (p:Person) ON (p.name);

CREATE INDEX club_name_idx IF NOT EXISTS
FOR (c:Club) ON (c.name);

CREATE INDEX entity_snapshot_idx IF NOT EXISTS
FOR (e:Entity) ON (e.snapshot_id);

CREATE FULLTEXT INDEX entity_search IF NOT EXISTS
FOR (e:Entity) ON EACH [e.name, e.canonical_title, e.aliases];
