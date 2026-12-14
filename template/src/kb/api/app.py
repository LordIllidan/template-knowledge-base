"""HTTP API: hybrid search, graph expansion and paths, grounded answers, ontology, source sync."""

from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse

from kb.api import schemas
from kb.api.auth import ADMIN, READ, Authenticator, require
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

    @app.exception_handler(ValueError)
    async def bad_request(_: Request, error: ValueError) -> JSONResponse:
        return _problem(400, "Invalid request", str(error))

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
        graph = container.search.expand(principal, body.query, body.entity_ids, body.hops, body.relations, body.limit)
        return schemas.SubgraphResponse.of(graph)

    @app.get("/api/graph/paths", tags=["graph"])
    def paths(
        principal: reader,
        source: Annotated[int, Query(alias="from")],
        target: Annotated[int, Query(alias="to")],
        max_hops: Annotated[int, Query(ge=1, le=3)] = 3,
    ) -> list[schemas.SubgraphResponse]:
        """How two entities are connected, shortest paths first."""
        return [schemas.SubgraphResponse.of(g) for g in container.search.paths(principal, source, target, max_hops)]

    @app.post("/api/answer", tags=["answer"])
    def answer(body: schemas.AnswerRequest, principal: reader) -> schemas.AnswerResponse:
        """Answer grounded in the knowledge base; `grounded` is false when no cited source supports it."""
        return schemas.AnswerResponse.of(container.answering.answer(body.question, principal))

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

    return app
