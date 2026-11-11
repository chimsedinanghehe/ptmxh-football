# Data sources and collection policy

1. English Wikipedia via MediaWiki Action API is the only production evidence source. Every page stores page ID,
   revision ID, canonical URL, retrieval timestamp and license note.
2. Vietnamese Wikipedia may be added only with identity cross-checking and the same provenance fields.
3. News/article URLs are not used for production relation extraction. The legacy allowlist remains empty.
4. Wikidata is identity/alias support; a lone statement is not treated as relation evidence.

The crawler is serial, identifies itself with `WIKI_USER_AGENT`, observes a configurable
delay, retries transient 429/5xx/maxlag errors, caches revisions and checkpoints each page.
It does not bypass access restrictions. Large raw/copyrighted content is gitignored.
Relation-oriented frontier entries come from generic MediaWiki search queries in
`config/seeds.yaml` and linked endpoints found in cached pages; no article title is manually selected.
