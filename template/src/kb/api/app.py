"""HTTP API: hybrid search, graph expansion and paths, grounded answers, ontology, source sync."""

from datetime import date
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse

from kb.api import schemas
from kb.api.auth import ADMIN, CURATE, READ, Authenticator, require
from kb.application.curation import CurationConflictError
from kb.application.worker import SYNC_SOURCE
from kb.bootstrap import Container
from kb.domain.model import Principal

PROBLEM = "application/problem+json"


def _problem(status_code: int, title: str, detail: str) -> JSONResponse:
    return JSONResponse(
        {"type": "about:blank", "title": title, "status": status_code, "detail": detail},
        status_code=status_code,
        media_type=PROBLEM,
    )


def create_app(container: Container, authenticator: Authenticator | None = None) -> FastAPI:
    app = FastAPI(
        title="Knowledge base API",
        version="1.0.0",
        description="RAG and knowledge graph over PostgreSQL (pgvector + Apache AGE), driven by the domain ontology.",
    )
    app.state.authenticator = authenticator or Authenticator(container.settings)
    reader = Annotated[Principal, require(READ)]
    admin = Annotated[Principal, require(ADMIN)]
    curator = Annotated[Principal, require(CURATE)]

    @app.exception_handler(ValueError)
    async def bad_request(_: Request, error: ValueError) -> JSONResponse:
        return _problem(400, "Invalid request", str(error))

    @app.exception_handler(CurationConflictError)
    async def conflict(_: Request, error: CurationConflictError) -> JSONResponse:
        return _problem(409, "Conflict", str(error))

    @app.exception_handler(KeyError)
    async def not_found(_: Request, error: KeyError) -> JSONResponse:
        return _problem(404, "Not found", str(error.args[0] if error.args else error))

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, error: HTTPException) -> JSONResponse:
        response = _problem(error.status_code, "Request failed", str(error.detail))
        response.headers.update(error.headers or {})
        return response

    @app.get("/healthz/live", tags=["health"])
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/healthz/ready", tags=["health"])
    def ready() -> JSONResponse:
        healthy = container.database.ping()
        return JSONResponse({"status": "ok" if healthy else "unavailable"}, status_code=200 if healthy else 503)

    @app.post("/api/search", tags=["search"])
    def search(body: schemas.SearchRequest, principal: reader) -> list[schemas.Hit]:
        """Hybrid search: full-text (with ontology synonyms) and vector rankings fused with RRF."""
        return [schemas.Hit.of(h) for h in container.search.hybrid(body.query, principal, body.k)]

    @app.post("/api/graph/expand", tags=["graph"])
    def expand(body: schemas.ExpandRequest, principal: reader) -> schemas.SubgraphResponse:
        """Entities and relations around the question's entities (or the given ones), with evidence."""
        graph = container.search.expand(
            principal, body.query, body.entity_ids, body.hops, body.relations, body.limit, body.as_of
        )
        return schemas.SubgraphResponse.of(graph)

    @app.get("/api/graph/paths", tags=["graph"])
    def paths(
        principal: reader,
        source: Annotated[int, Query(alias="from")],
        target: Annotated[int, Query(alias="to")],
        max_hops: Annotated[int, Query(ge=1, le=3)] = 3,
        as_of: date | None = None,
    ) -> list[schemas.SubgraphResponse]:
        """How two entities are connected, shortest paths first (with `as_of`: only relations valid that day)."""
        found = container.search.paths(principal, source, target, max_hops, as_of)
        return [schemas.SubgraphResponse.of(g) for g in found]

    @app.post("/api/answer", tags=["answer"])
    def answer(body: schemas.AnswerRequest, principal: reader) -> schemas.AnswerResponse:
        """Answer grounded in the knowledge base; `grounded` is false when no cited source supports it."""
        return schemas.AnswerResponse.of(container.answering.answer(body.question, principal, body.mode))

    @app.get("/api/ontology", tags=["ontology"])
    def ontology(_: reader) -> schemas.OntologyResponse:
        return schemas.OntologyResponse.of(container.ontology)

    @app.post("/api/sources/{source_id}/sync", tags=["sources"], status_code=status.HTTP_202_ACCEPTED)
    def sync(source_id: str, _: admin) -> schemas.SyncAccepted:
        """Queue a sync of one source (the worker processes it)."""
        if source_id not in {s.id for s in container.sources.sources}:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown source {source_id}")
        container.queue.enqueue(SYNC_SOURCE, {"source_id": source_id}, dedupe_key=source_id)
        return schemas.SyncAccepted(source_id=source_id)

    @app.get("/api/curation/rejected-facts", tags=["curation"])
    def rejected_facts(
        _: curator,
        status_filter: Annotated[str, Query(alias="status", pattern="^(open|accepted|dismissed)$")] = "open",
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[schemas.RejectedFactItem]:
        """Facts the ontology rejected at extraction, for review."""
        return [schemas.RejectedFactItem.of(f) for f in container.curation.rejected_facts(status_filter, limit, offset)]

    @app.post("/api/curation/rejected-facts/{fact_id}/accept", tags=["curation"])
    def accept_fact(fact_id: int, principal: curator) -> schemas.AcceptedFact:
        """Store the fact if the current ontology allows it (409 with the reasons otherwise)."""
        entities, relations = container.curation.accept(fact_id, principal.subject)
        return schemas.AcceptedFact(entities=entities, relations=relations)

    @app.post("/api/curation/rejected-facts/{fact_id}/dismiss", tags=["curation"], status_code=204)
    def dismiss_fact(fact_id: int, principal: curator) -> None:
        container.curation.dismiss(fact_id, principal.subject)

    @app.get("/api/curation/merge-candidates", tags=["curation"])
    def merge_candidates(
        _: curator,
        status_filter: Annotated[str, Query(alias="status", pattern="^(open|rejected)$")] = "open",
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[schemas.MergeCandidateItem]:
        """Entities that may be the same thing under two names, highest score first."""
        return [schemas.MergeCandidateItem.of(c) for c in container.resolution.candidates(status_filter, limit, offset)]

    @app.post("/api/curation/merge-candidates/{candidate_id}/merge", tags=["curation"])
    def merge(candidate_id: int, principal: curator) -> schemas.MergeResult:
        outcome = container.curation.merge(candidate_id, principal.subject)
        return schemas.MergeResult(
            moved_relation_ids=list(outcome.moved_relation_ids),
            removed_relation_ids=list(outcome.removed_relation_ids),
        )

    @app.post("/api/curation/merge-candidates/{candidate_id}/reject", tags=["curation"], status_code=204)
    def reject_merge(candidate_id: int, principal: curator) -> None:
        container.curation.reject_merge(candidate_id, principal.subject)

    return app
