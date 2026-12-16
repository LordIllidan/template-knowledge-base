# Roadmapa szablonu knowledge-base

Plan rozbudowy po v1 (PR #1, #2). Każdy etap = gałąź + PR (stackowane na poprzednim), każde zadanie =
osobny commit z testami. Etap jest skończony, gdy `ci/test-template.sh` przechodzi w CI (oba warianty,
obraz). Zasady: porty w `application/`, adaptery w `infrastructure/`, testy architektury aktualizowane
razem z kodem, dokumentacja w `docs/references/` w tym samym commicie, nowe zależności nazwane w PR.

Domyślne wybory (do zmiany przez właściciela przed startem etapu) oznaczone **[domyślnie]**.

## Etap 1: jakość wyników (P1)

### 1.1 Ewaluacja na prawdziwych modelach
- [x] `kb eval --live`: ten sam zestaw pytań, ale aktywne `EMBEDDING_*` i `LLM_PROVIDER=claude`.
- [x] Ocena odpowiedzi: ugruntowanie (każde zdanie ma cytat), poprawność względem `expected_answer`
      — sędzia Claude ze structured output **[domyślnie]**, wynik 0..1 na pytanie.
- [x] Koszt: tokeny (usage) i liczba wywołań embeddingów na przebieg; raport JSON + podsumowanie Markdown.
- [x] Osobne progi `eval/live.yaml` (recall@k, MRR, groundedness, correctness, max koszt).
- [x] Workflow `eval-live.yml` w wygenerowanym repo: `workflow_dispatch` + co tydzień, environment `eval`
      z sekretami `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`; raport jako artefakt i job summary.
- [x] Testy: sędzia i licznik kosztów na stubach klientów (bez sieci).

### 1.2 Reranker
- [x] Port `Reranker` (query, hity -> hity z nową kolejnością i score).
- [x] Adaptery: `none` **[domyślnie]**, `claude` (listwise, structured output, Haiku),
      `http` (API `/rerank` w kształcie Cohere/Voyage/Jina/TEI).
- [x] `SearchService`: rerank top `RERANK_CANDIDATES` (30) po RRF, przed ACL-safe obcięciem do k.
- [x] Eval: porównanie z/bez rerankera w raporcie live.

### 1.3 Kontekstowe chunki
- [x] Migracja: `chunk.context` (tekst), wliczany do embeddingu i FTS, nie do cytatu.
- [x] `sources.yaml`: `contextualize: true` per źródło.
- [x] Generacja przez LLM per chunk z cache'owanym promptem dokumentu (prompt caching), wersja w
      `CONTEXTUALIZER_VERSION`; zmiana wersji = ponowne przeliczenie.
- [x] `RecordedLanguageModel`/`NoLanguageModel`: deterministycznie (nagranie lub tytuł + ścieżka nagłówków).
- [x] Testy: zmiana chunka przelicza tylko jego kontekst i embedding.

### 1.4 Rozwiązywanie encji
- [x] Kandydaci do scalenia: ta sama klasa, podobieństwo nazw (`pg_trgm`) i embeddingów encji.
- [x] Tabela `entity_merge_candidate` (para, score, powód, status).
- [x] Scalanie: relacje i dowody przenoszone na encję docelową, nazwa scalanej jako alias, projekcja AGE
      aktualizowana; historia w `entity_merge_log` (cofnięcie ręczne: alias + ponowna ekstrakcja).
- [x] Auto-scalanie powyżej progu wyłączone **[domyślnie]**; decyzje przez kuratora (2.1).

## Etap 2: graf i ontologia w praktyce (P2)

### 2.1 Kurator faktów
- [x] Scope `kb.curate`; API: lista odrzuconych faktów i kandydatów do scalenia (filtry, paginacja),
      akceptuj / odrzuć / scal; każda decyzja w `curation_log` (kto, kiedy, co).
- [x] Zaakceptowany fakt przechodzi ponownie `Ontology.check` (kurator nie obchodzi ontologii); cały graf
      sprawdza SHACL (`kb ontology validate`).
- [x] Narzędzie MCP tylko do odczytu kolejki (agent proponuje, człowiek decyduje).

### 2.2 Wersjonowanie ontologii
- [x] Snapshot ontologii (hash + lista klas/relacji) zapisany przy każdej ekstrakcji.
- [x] `kb ontology diff`: dodane / usunięte / przemianowane (`owl:deprecated` + `dcterms:isReplacedBy`)
      i liczba dotkniętych encji i relacji w bazie.
- [x] `kb ontology migrate`: przemianowania przepisane w tabelach i AGE, usunięte typy -> fakty do
      kuratora, ponowna ekstrakcja tylko chunków z dotkniętymi typami.
- [x] Bramka CI: zmiana struktury (odcisk) bez wpisu w `ontology/CHANGELOG.md` = czerwone.

### 2.3 Fakty w czasie
- [x] Ontologia: adnotacja `kb:temporal true` na relacjach z okresem ważności.
- [x] Ekstrakcja: opcjonalne `valid_from` / `valid_to` (ISO 8601) dla takich relacji.
- [x] Migracja: kolumny w `relation`, właściwości krawędzi AGE.
- [x] API/MCP: parametr `as_of` w expand / paths (relacje nieważne w dniu X pominięte; wyszukiwanie
      tekstowe dotyczy dokumentów, nie faktów, więc bez `as_of`).

### 2.4 Pytania globalne (społeczności grafu)
- [x] Wykrywanie społeczności: Leiden/Louvain na grafie relacji (`networkx` **[domyślnie]**), job workera
      po zmianach grafu, hierarchia 2 poziomów.
- [x] Streszczenia społeczności przez LLM (z dowodami per fakt), tabela `community`; dobór społeczności do
      pytania po słowach i rozmiarze (embedding streszczeń: później, jeśli dobór okaże się za słaby).
- [x] `/api/answer` `mode: global` (top 12 streszczeń w jednym kroku), `mode: auto` wybiera tryb.
- [x] Test end-to-end pytania globalnego na korpusie (eval live: dopisać pytania z `expected_answer`).

## Etap 3: produkcja (P3)

### 3.1 Obserwowalność
- [x] OpenTelemetry: trace'y FastAPI, psycopg, httpx, wywołań LLM (spany z modelem i tokenami).
- [x] Metryki: długość kolejki i wiek najstarszego zadania (opóźnienie zasilania), tokeny per model, czas
      żądań API (w tym wyszukiwania); eksport OTLP (`OTEL_EXPORTER_OTLP_ENDPOINT`).
- [x] Logi JSON z trace id; testy na eksporterach w pamięci (spany API, SQL, LLM, metryki, logi).

### 3.2 Ochrona API
- [x] Limity per subject i endpoint (token bucket w PostgreSQL: działa przy wielu instancjach);
      `/api/answer` osobny, niższy limit; 429 z `Retry-After`.
- [x] Audyt: tabela `audit_event` (subject, endpoint, hash zapytania; treść opcjonalnie), retencja.

### 3.3 Wdrożenie
- [x] ADR: gdzie działa Apache AGE (Azure Database for PostgreSQL, własny Postgres / Kubernetes z obrazem
      `docker/postgres`; nie AWS RDS / Cloud SQL) i co wtedy. (`docs/decisions/0002-postgres-hosting.md`)
- [x] Manifesty: kustomize **[domyślnie]** (api, worker, mcp; overlay `dev` z Postgresem), walidacja
      `kubeconform` w CI. (`deploy/`, `just deploy-check`, job `manifests` w `security.yml`; MCP działa
      po stdio, więc nie jest workloadem w klastrze)
- [x] Backup / restore: tabele są prawdą, graf AGE odtwarzany `kb graph-rebuild`; runbook i test
      odtworzenia w CI (dump -> nowa baza -> rebuild -> eval). (`docs/references/operations.md`,
      `tests/integration/test_backup_restore.py`; `kb graph-rebuild` naprawia OID grafu w `ag_catalog`
      po `pg_restore`)

### 3.4 Workflowy wygenerowanego repo w prawdziwym repo
- [x] Decyzja właściciela: repo-piaskownica (np. `template-knowledge-base-sandbox`) i token do pushu.
- [x] Job w `template.yml`: render -> push do piaskownicy -> uruchomienie `ci.yml`, `security.yml`,
      `mutation.yml`, `change-review.yml` -> wynik.

## Etap 4: rozszerzenia (P4)

### 4.1 Konektory i formaty
- [x] Confluence (REST v2: space, strony jako storage HTML; ACL ze `sources.yaml`, ograniczenia stron nie
      są mapowane).
- [x] S3 / MinIO (bucket + prefiks; zmiany wykrywa skrót treści jak w innych konektorach).
- [x] SharePoint / OneDrive (Microsoft Graph, client credentials; ACL ze `sources.yaml`).
- [x] Webhook `POST /api/sources/{id}/webhook` z HMAC (GitHub/GitLab push, Confluence) -> sync natychmiast.
- [x] OCR skanów: docling-serve po HTTP (`OCR_URL`), bez ciężkich zależności w obrazie.

### 4.2 UI
- [x] Decyzja właściciela: remote w `angular-mf` (preset `remote_preset: knowledge-base`,
      LordIllidan/template-angular-mf#2).
- [x] Widoki: wyszukiwarka z cytatami, eksplorator grafu (sąsiedztwo, ścieżki), kolejka kuratora.

### 4.3 Multi-tenancy
- [x] `tenant_id` we wszystkich tabelach + Row Level Security (`app.tenant` per transakcja) i rola
      `kb_app` (RLS nie działa dla superusera).
- [x] Tenant z claimu tokenu; AGE współdzielony (relacje zawsze w obrębie tenanta, zapytania startują od
      encji widocznych przez RLS).
- [x] Testy izolacji: wyszukiwanie, encje, chunki, API i kolejka zadań nie widzą danych innego tenanta.

## Postęp

| Etap | Gałąź | PR | Stan |
|---|---|---|---|
| 1 | `feat/roadmap-1-quality` | #3 | gotowe, CI |
| 2 | `feat/roadmap-2-graph` | #4 | gotowe, CI |
| 3 | `feat/roadmap-3-production` | #5 | gotowe (3.4: piaskownica + `sandbox.yml` w #6) |
| 4 | `feat/roadmap-4-extensions` | #6 | gotowe (4.2: template-angular-mf#2) |
