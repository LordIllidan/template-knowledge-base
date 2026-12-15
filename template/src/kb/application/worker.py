"""Background work: scheduled source syncs and the job queue (extraction per chunk). Jobs are idempotent, so
a retry after a crash repeats work without duplicating facts."""

import logging
from collections.abc import Callable
from datetime import timedelta

from kb.application.communities import CommunityService
from kb.application.extraction import ExtractionService
from kb.application.ingestion import EXTRACT_CHUNK, IngestionService
from kb.application.ports import Clock, DocumentStore, JobQueue
from kb.application.resolution import EntityResolutionService
from kb.application.sources import SourcesConfig

log = logging.getLogger(__name__)

SYNC_SOURCE = "sync_source"
FIND_MERGE_CANDIDATES = "find_merge_candidates"
DETECT_COMMUNITIES = "detect_communities"
PRUNE_AUDIT = "prune_audit"


class Worker:
    def __init__(
        self,
        queue: JobQueue,
        documents: DocumentStore,
        sources: SourcesConfig,
        ingestion: IngestionService,
        extraction: ExtractionService,
        clock: Clock,
        resolution: EntityResolutionService | None = None,
        resolution_minutes: int | None = None,
        communities: CommunityService | None = None,
        community_minutes: int | None = None,
        prune_audit: Callable[[], int] | None = None,
    ) -> None:
        self._queue = queue
        self._documents = documents
        self._sources = sources
        self._ingestion = ingestion
        self._extraction = extraction
        self._clock = clock
        self._resolution = resolution
        self._resolution_minutes = resolution_minutes
        self._periodic = [
            (kind, minutes)
            for kind, service, minutes in [
                (FIND_MERGE_CANDIDATES, resolution, resolution_minutes),
                (DETECT_COMMUNITIES, communities, community_minutes),
                (PRUNE_AUDIT, prune_audit, 24 * 60),
            ]
            if service is not None and minutes is not None
        ]
        self._communities = communities
        self._prune_audit = prune_audit

    def schedule_due_sources(self) -> list[str]:
        """Queue a sync for every enabled source whose interval has passed since the last queued sync."""
        due: list[str] = []
        now = self._clock.now()
        for source in self._sources.sources:
            if not source.enabled or source.schedule_minutes is None:
                continue
            last = self._queue.last_enqueued(SYNC_SOURCE, source.id)
            if last is None or now - last >= timedelta(minutes=source.schedule_minutes):
                self._queue.enqueue(SYNC_SOURCE, {"source_id": source.id}, dedupe_key=source.id)
                due.append(source.id)
        for kind, minutes in self._periodic:
            last = self._queue.last_enqueued(kind, "all")
            if last is None or now - last >= timedelta(minutes=minutes):
                self._queue.enqueue(kind, {}, dedupe_key="all")
                due.append(kind)
        return due

    def backfill(self, limit: int = 500) -> tuple[int, int]:
        """Repair what an interrupted run or a new model/extractor version left behind: chunks without an
        embedding in the current space, and chunks not extracted by the current extractor."""
        embedded = self._ingestion.backfill_embeddings(limit)
        profiles = {s.id: s.extraction_profile for s in self._sources.sources}
        missing = self._documents.chunks_not_extracted(self._extraction.extractor, limit)
        for chunk_id, source_id in missing:
            profile = profiles.get(source_id, "default")
            self._queue.enqueue(EXTRACT_CHUNK, {"chunk_id": chunk_id, "profile": profile}, dedupe_key=str(chunk_id))
        return embedded, len(missing)

    def run_once(self) -> bool:
        """Process one job; False when the queue is empty."""
        job = self._queue.claim()
        if job is None:
            return False
        try:
            if job.kind == SYNC_SOURCE:
                self._ingestion.sync_source(self._sources.source(str(job.payload["source_id"])))
            elif job.kind == FIND_MERGE_CANDIDATES and self._resolution is not None:
                self._resolution.find_candidates()
            elif job.kind == DETECT_COMMUNITIES and self._communities is not None:
                self._communities.refresh()
            elif job.kind == PRUNE_AUDIT and self._prune_audit is not None:
                log.info("audit events pruned: %d", self._prune_audit())
            elif job.kind == EXTRACT_CHUNK:
                self._extraction.extract_chunk(int(job.payload["chunk_id"]), str(job.payload.get("profile", "default")))
            else:
                raise ValueError(f"unknown job kind {job.kind}")
        except Exception as error:
            log.exception("job %s (%s) failed", job.id, job.kind)
            self._queue.fail(job.id, f"{type(error).__name__}: {error}")
        else:
            self._queue.complete(job.id)
        return True
