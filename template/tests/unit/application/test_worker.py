from kb.application.extraction import ExtractionService
from kb.application.ingestion import EXTRACT_CHUNK, IngestionService
from kb.application.ports import RawDocument
from kb.application.sources import Source, SourcesConfig
from kb.application.worker import SYNC_SOURCE, Worker
from tests.unit.fakes import (
    FakeClock,
    FakeConnector,
    FakeEmbedder,
    FakeGraph,
    FakeLanguageModel,
    FakeParser,
    FakeQueue,
    InMemoryKnowledgeBase,
    extraction,
    sample_ontology,
)


class Setup:
    def __init__(self) -> None:
        self.clock = FakeClock()
        self.store = InMemoryKnowledgeBase()
        self.queue = FakeQueue(self.clock)
        self.connector = FakeConnector([RawDocument("a.md", "text/markdown", b"# Acme\n\nAcme to firma.")])
        self.model = FakeLanguageModel({"Acme": extraction([("Acme", "Organization")])})
        self.sources = SourcesConfig(
            sources=(
                Source(id="hourly", connector="filesystem", schedule_minutes=60),
                Source(id="manual", connector="filesystem"),
                Source(id="off", connector="filesystem", schedule_minutes=1, enabled=False),
            )
        )
        graph, embedder = FakeGraph(), FakeEmbedder()
        ingestion = IngestionService(
            self.store, self.store, graph, embedder, FakeParser(), {"filesystem": self.connector}, self.queue
        )
        extractor = ExtractionService(
            self.store, self.store, graph, self.model, embedder, sample_ontology(), self.sources, "fake"
        )
        self.worker = Worker(self.queue, self.store, self.sources, ingestion, extractor, self.clock)


def test_scheduled_sources_are_queued_once_per_interval() -> None:
    setup = Setup()

    assert setup.worker.schedule_due_sources() == ["hourly"]
    setup.worker.run_once()
    setup.clock.advance(30)
    assert setup.worker.schedule_due_sources() == []
    setup.clock.advance(30)
    assert setup.worker.schedule_due_sources() == ["hourly"]


def test_sync_job_ingests_and_queues_extraction_which_the_next_run_processes() -> None:
    setup = Setup()
    setup.worker.schedule_due_sources()

    while setup.worker.run_once():
        pass

    assert [j["status"] for j in setup.queue.jobs] == ["done", "done"]
    assert [j["kind"] for j in setup.queue.jobs] == [SYNC_SOURCE, EXTRACT_CHUNK]
    assert [e.name for e in setup.store.entities_by_id.values()] == ["Acme"]


def test_failed_job_is_recorded_and_does_not_stop_the_worker() -> None:
    setup = Setup()
    setup.queue.enqueue("unknown", {})
    setup.queue.enqueue(SYNC_SOURCE, {"source_id": "missing"})

    assert setup.worker.run_once()
    assert setup.worker.run_once()
    assert not setup.worker.run_once()
    assert [j["status"] for j in setup.queue.jobs] == ["failed", "failed"]
    assert "unknown job kind" in setup.queue.jobs[0]["error"]


def test_backfill_queues_chunks_never_extracted() -> None:
    setup = Setup()
    setup.queue.enqueue(SYNC_SOURCE, {"source_id": "manual"})
    setup.worker.run_once()
    setup.queue.jobs = [j for j in setup.queue.jobs if j["kind"] != EXTRACT_CHUNK]

    embedded, queued = setup.worker.backfill()

    assert (embedded, queued) == (0, 1)
    assert setup.queue.of_kind(EXTRACT_CHUNK)[0]["payload"] == {"chunk_id": 1 + 1, "profile": "default"}
