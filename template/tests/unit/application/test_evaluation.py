import pytest
from pydantic import ValidationError

from kb.application.evaluation import EvaluationService, parse_suite
from kb.application.search import SearchService
from kb.domain.model import ParsedDocument
from kb.domain.text import TextChunk
from tests.unit.fakes import (
    FakeEmbedder,
    FakeGraph,
    FakeLanguageModel,
    InMemoryKnowledgeBase,
    extraction,
    sample_ontology,
)


def evaluation(model: FakeLanguageModel | None = None) -> EvaluationService:
    store = InMemoryKnowledgeBase()
    embedder = FakeEmbedder()
    for uri, text, acl in [
        ("gwarancja.md", "Gwarancja trwa pięć lat.", ()),
        ("plan.md", "Plan rozwoju na 2027 rok.", ("management",)),
    ]:
        document_id = store.save_document("s", ParsedDocument(uri, uri, text, acl))
        chunk_id = store.apply_chunk_changes(document_id, {}, [TextChunk(0, "", text, uri)], [], uri)[0]
        store.store_chunk_embeddings(embedder.space, {chunk_id: embedder.embed([text])[0]})
    ontology = sample_ontology()
    search = SearchService(store, store, FakeGraph(), embedder, ontology)
    return EvaluationService(search, model or FakeLanguageModel(), ontology)


def test_retrieval_metrics_pass_their_thresholds() -> None:
    suite = parse_suite(
        {
            "thresholds": {"k": 2, "recall_at_k": 1.0, "mrr": 1.0},
            "retrieval": [
                {"question": "Ile trwa gwarancja?", "expect_documents": ["gwarancja.md"]},
                {"question": "Plan rozwoju?", "expect_documents": ["plan.md"], "groups": ["management"]},
            ],
        }
    )

    report = evaluation().run(suite)

    assert report.passed
    assert report.metrics == {"recall@2": 1.0, "mrr": 1.0}


def test_retrieval_below_threshold_fails_and_lists_the_miss() -> None:
    suite = parse_suite(
        {
            "thresholds": {"k": 2, "recall_at_k": 1.0, "mrr": 0.5},
            "retrieval": [{"question": "Plan rozwoju?", "expect_documents": ["plan.md"]}],
        }
    )

    report = evaluation().run(suite)

    assert not report.passed
    assert report.failures[0].startswith("recall@2 = 0.000")
    assert "plan.md" in report.misses[0]


def test_extraction_precision_and_recall_against_golden_facts() -> None:
    model = FakeLanguageModel(
        {"Anna": extraction([("Anna", "Person"), ("Acme", "Organization")], [("Anna", "worksFor", "Acme")])}
    )
    suite = parse_suite(
        {
            "thresholds": {"recall_at_k": 0, "mrr": 0, "extraction_precision": 1.0, "extraction_recall": 0.6},
            "extraction": [
                {"text": "Anna pracuje dla Acme.", "expect": [["Anna", "worksFor", "Acme"]]},
                {"text": "Beta produkuje Aurę.", "expect": [["Beta", "manufactures", "Aura"]]},
            ],
        }
    )

    report = evaluation(model).run(suite)

    assert report.metrics == {"extraction_precision": 1.0, "extraction_recall": 0.5}
    assert report.failures == ["extraction_recall = 0.500 < threshold 0.600"]
    assert report.misses == ["missing fact beta manufactures aura"]


def test_cases_without_expected_documents_are_rejected() -> None:
    with pytest.raises(ValidationError):
        parse_suite(
            {"thresholds": {"recall_at_k": 1, "mrr": 1}, "retrieval": [{"question": "?", "expect_documents": []}]}
        )
