# template-knowledge-base

Copier template: knowledge base for RAG and knowledge graphs on one PostgreSQL 18 database (pgvector +
full-text + Apache AGE), driven by an ontology (OWL classes and relations, SKOS vocabularies, SHACL shapes),
with configurable incremental ingestion, a search/graph/answer API, an MCP server for agents and retrieval
quality gates. Python 3.13 (FastAPI, psycopg, uv), built for AI-agent-driven development (deterministic
quality gates, architecture tests, agent guide). Part of [agentic-templates](https://github.com/LordIllidan/agentic-templates).

```sh
copier copy --trust gh:LordIllidan/template-knowledge-base ./kb-legal
copier update --trust          # inside a generated repo
```

The template is verified by rendering it and running the generated repo's `just check`
(`ci/test-template.sh`, run by `.github/workflows/template.yml`). Design and rationale:
`research/08-knowledge-base-rag-graph.md` in agentic-templates.
