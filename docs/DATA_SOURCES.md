# Data sources and collection policy

1. English Wikipedia via MediaWiki Action API is primary. Every page stores page ID,
   revision ID, canonical URL, retrieval timestamp and license note.
2. Vietnamese Wikipedia may be added only with identity cross-checking.
3. News is restricted to manually curated HTTPS URLs in `config/targeted_articles.yaml`.
4. Wikidata is identity/alias support; a lone statement is not treated as textual evidence.

The crawler is serial, identifies itself with `WIKI_USER_AGENT`, observes a configurable
delay, retries transient 429/5xx/maxlag errors, caches revisions and checkpoints each page.
It does not bypass access restrictions. Large raw/copyrighted content is gitignored.

