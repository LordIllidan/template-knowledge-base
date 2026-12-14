"""RAG answers: context from hybrid search and the knowledge graph, an answer that must cite that context.
An answer citing nothing, or citing chunks it was not given, is not returned as grounded."""

from kb.application.ports import LanguageModel
from kb.application.search import SearchService
from kb.domain.model import Answer, Principal, SearchHit

NO_EVIDENCE = "Nie znalazłem w bazie wiedzy źródeł, które pozwalają odpowiedzieć na to pytanie."
TEXT_CONTEXT = 8
GRAPH_CONTEXT = 4


class AnsweringService:
    def __init__(self, search: SearchService, model: LanguageModel) -> None:
        self._search = search
        self._model = model

    def answer(self, question: str, principal: Principal) -> Answer:
        contexts = self.context(question, principal)
        if not contexts:
            return Answer(NO_EVIDENCE, (), grounded=False)
        draft = self._model.answer(question, contexts)
        by_id = {hit.chunk_id: hit for hit in contexts}
        cited = tuple(by_id[i] for i in dict.fromkeys(draft.cited_chunk_ids) if i in by_id)
        invented = [i for i in draft.cited_chunk_ids if i not in by_id]
        if not cited or invented:
            return Answer(NO_EVIDENCE, cited, grounded=False)
        return Answer(draft.text, cited, grounded=True)

    def context(self, question: str, principal: Principal) -> list[SearchHit]:
        """Top text hits plus the chunks proving relations around the question's entities, deduplicated."""
        hits = self._search.hybrid(question, principal, TEXT_CONTEXT)
        graph = self._search.expand(principal, query=question, hops=1, limit=GRAPH_CONTEXT * 3)
        seen = {hit.chunk_id for hit in hits}
        for hit in graph.evidence:
            if hit.chunk_id not in seen and len(hits) < TEXT_CONTEXT + GRAPH_CONTEXT:
                seen.add(hit.chunk_id)
                hits.append(hit)
        return hits
