# Ingestion: feeding and updating the knowledge base

## Sources (`sources.yaml`)

| Field | Meaning |
|---|---|
| `id` | stable identifier (kebab-case); documents are unique per source and URI |
| `connector` | `filesystem` (`path` under `INGEST_ROOT`, `glob`) or `http` (`urls`); add more in `infrastructure/connectors.py` |
| `schedule_minutes` | the worker queues a sync when this much time passed since the last one (none = manual) |
| `chunking` | `max_chars`, `overlap_chars`; chunks follow Markdown headings and keep the heading path |
| `extraction_profile` | subset of the ontology for this source (`extraction_profiles`), or `enabled: false` |
| `acl` | groups that may see the documents; empty = everyone with `kb.read` |

The file is validated at startup and by `just ontology` (profiles against the ontology).

## Update semantics

| Event | What happens |
|---|---|
| Unchanged item | one hash comparison (title, text and ACL); nothing else |
| Changed item | chunks diffed by content hash: unchanged chunks keep their embeddings and facts; new chunks are embedded and queued for extraction; removed chunks delete their evidence |
| Removed item | document tombstoned, its chunks deleted; relations and entities no remaining chunk proves are pruned from the tables and the AGE graph |
| Empty listing | **nothing is deleted** (an outage or a wrong path looks the same); delete explicitly |
| Missing source directory, HTTP error | the sync fails, nothing changes; the job is retried with backoff |
| New embedding model | new `EMBEDDING_SPACE`: the worker backfills vectors; switch when complete |
| New extraction prompt/model/rules | bump `EXTRACTOR_VERSION`: the worker re-queues chunks without a run of the new version |

All steps are idempotent: a retried job repeats work without duplicating facts (unique constraints,
`ON CONFLICT`, evidence keyed by chunk and extractor).

## Running it

- `just sync [source...]` — now, in the foreground (local work, backfills).
- `kb worker` — production: scheduled syncs, extraction jobs, backfills; scale by running more workers
  (jobs are claimed with `SKIP LOCKED`).
- `POST /api/sources/{id}/sync` (scope `kb.admin`) — queue a sync, e.g. from a webhook of the source system.

## Adding a source kind (skill `add-source`)

Implement `Connector.fetch(options) -> Iterator[RawDocument]` in `infrastructure/connectors.py`: stay inside
the configured boundary (paths, hosts), raise on errors instead of returning nothing, set `acl` if the
source knows permissions, and register it in `bootstrap.py` and the `connector` literal of `Source`.
Integration-test it against a local fake server or directory, never the real system.
