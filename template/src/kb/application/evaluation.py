"""Quality evaluation of the knowledge base against eval/*.yaml: retrieval (recall@k, MRR) and extraction
(precision/recall of golden facts). `kb eval` fails when a metric drops below its threshold."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from kb.application.ports import LanguageModel
from kb.application.search import SearchService
from kb.domain.evaluation import precision_recall, recall_at_k, reciprocal_rank
from kb.domain.model import Principal
from kb.domain.ontology import Ontology, local_name


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RetrievalCase(_Strict):
    question: str
    expect_documents: tuple[str, ...] = Field(min_length=1)
    groups: tuple[str, ...] = ()


class ExtractionCase(_Strict):
    text: str
    expect: tuple[tuple[str, str, str], ...] = Field(description="(subject, relation local name, object)")


class Thresholds(_Strict):
    k: int = 5
    recall_at_k: float = Field(ge=0, le=1)
    mrr: float = Field(ge=0, le=1)
    extraction_precision: float = Field(default=0.0, ge=0, le=1)
    extraction_recall: float = Field(default=0.0, ge=0, le=1)


class EvalSuite(_Strict):
    thresholds: Thresholds
    retrieval: tuple[RetrievalCase, ...] = ()
    extraction: tuple[ExtractionCase, ...] = ()


def parse_suite(data: Any) -> EvalSuite:
    return EvalSuite.model_validate(data)


@dataclass(slots=True)
class EvalReport:
    metrics: dict[str, float] = field(default_factory=dict[str, float])
    failures: list[str] = field(default_factory=list[str])
    misses: list[str] = field(default_factory=list[str])

    @property
    def passed(self) -> bool:
        return not self.failures


class EvaluationService:
    def __init__(self, search: SearchService, model: LanguageModel, ontology: Ontology) -> None:
        self._search = search
        self._model = model
        self._ontology = ontology

    def run(self, suite: EvalSuite) -> EvalReport:
        report = EvalReport()
        t = suite.thresholds
        if suite.retrieval:
            recalls, ranks = self._retrieval(suite.retrieval, t.k, report)
            report.metrics[f"recall@{t.k}"] = sum(recalls) / len(recalls)
            report.metrics["mrr"] = sum(ranks) / len(ranks)
            self._gate(report, f"recall@{t.k}", t.recall_at_k)
            self._gate(report, "mrr", t.mrr)
        if suite.extraction:
            precision, recall = self._extraction(suite.extraction, report)
            report.metrics["extraction_precision"] = precision
            report.metrics["extraction_recall"] = recall
            self._gate(report, "extraction_precision", t.extraction_precision)
            self._gate(report, "extraction_recall", t.extraction_recall)
        return report

    def _retrieval(self, cases: Sequence[RetrievalCase], k: int, report: EvalReport) -> tuple[list[float], list[float]]:
        recalls: list[float] = []
        ranks: list[float] = []
        for case in cases:
            principal = Principal("eval", frozenset(case.groups))
            uris = list(dict.fromkeys(hit.document_uri for hit in self._search.hybrid(case.question, principal, k * 3)))
            recalls.append(recall_at_k(uris, case.expect_documents, k))
            ranks.append(reciprocal_rank(uris, case.expect_documents))
            if recalls[-1] < 1.0:
                report.misses.append(f"{case.question!r}: expected {list(case.expect_documents)}, got {uris[:k]}")
        return recalls, ranks

    def _extraction(self, cases: Sequence[ExtractionCase], report: EvalReport) -> tuple[float, float]:
        found: set[tuple[int, str, str, str]] = set()
        expected: set[tuple[int, str, str, str]] = set()
        for number, case in enumerate(cases):
            checked = self._ontology.check(self._model.extract(case.text, self._ontology))
            facts = {
                (number, r.subject.casefold(), local_name(r.relation_iri), r.object.casefold())
                for r in checked.relations
            }
            golden = {(number, s.casefold(), rel, o.casefold()) for s, rel, o in case.expect}
            found |= facts
            expected |= golden
            report.misses.extend(f"missing fact {s} {rel} {o}" for _, s, rel, o in sorted(golden - facts))
        result = precision_recall(found, expected)
        return result.precision, result.recall

    @staticmethod
    def _gate(report: EvalReport, metric: str, threshold: float) -> None:
        if report.metrics[metric] < threshold:
            report.failures.append(f"{metric} = {report.metrics[metric]:.3f} < threshold {threshold:.3f}")
