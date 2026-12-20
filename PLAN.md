# PLAN.md — Agentic RAG Document Intelligence API

> Project roadmap and status. Last updated 2026-12-20. For architecture, commands and conventions see CLAUDE.md (local, gitignored) and README.md.

## Goal

Ship a production-shaped, **100% free-tier** RAG REST service:

- Upload PDF / DOCX / TXT / MD → chunk → embed locally → store in ChromaDB
- Ask questions via `/ask` (JSON) or `/ask/stream` (SSE); answers cite `[filename:page]`, and citations that match no retrieved chunk are reported
- Per-`session_id` conversational memory
- Self-evaluate with RAGAS (faithfulness, answer_relevancy, context_precision) through a CLI, a `/evaluate` endpoint and a CI quality gate
- Next.js chat UI with streaming and dark/light mode
- One-command Docker deployment behind Caddy (HTTPS)

Target reviewer: a hiring manager opening the repo. Every decision should pay rent as either production signal or interview-story signal.

## Stack (current)

| Layer | Choice | Notes |
|---|---|---|
| LLM | **Groq `openai/gpt-oss-120b`** | Fallback `openai/gpt-oss-20b`. Groq retired the original Llama default. Free tier is ~100 requests/day per model. |
| Embeddings | **`BAAI/bge-small-en-v1.5`** (local, CPU) | 384-dim, baked into the Docker image, `HF_HUB_OFFLINE=1` at runtime |
| Retrieval | Chroma semantic + BM25 → Reciprocal Rank Fusion → cross-encoder rerank (`ms-marco-MiniLM-L-6-v2`) → relevance threshold | No-answer guard skips the LLM when nothing is relevant |
| Vector store | **ChromaDB** (embedded locally, server mode in Docker) | One collection, `doc_id` metadata filter |
| API | FastAPI + Pydantic v2, served by gunicorn/uvicorn | Mounted at `/v1` and unprefixed; `X-API-Key` auth |
| Shared state | Postgres (registry), Redis (sessions + ARQ queue) | Optional; in-process fallbacks keep local dev and tests dependency-free |
| Chains | LangChain 1.x LCEL | `create_history_aware_retriever` + `create_retrieval_chain` |
| Judge (RAGAS) | Same Groq model + local BGE embeddings | |
| Frontend | **Next.js 14** (App Router, React 18, TypeScript, Zustand, Tailwind) | Replaced the original Streamlit UI |
| Edge / ops | Caddy (HTTPS, `/v1/*` only), Prometheus `/metrics`, `/healthz` + `/readyz`, JSON logs, optional Sentry | |
| Container | Docker + docker-compose (api, worker, postgres, redis, chroma, frontend, caddy) | API image ~3.6 GB (CPU-only torch) |
| CI | GitHub Actions: backend, frontend, docker, rag-quality | `rag-quality` runs on schedule / manual only |

Only external signup: a free Groq account.

## File layout (tracked)

```
.
├── README.md  PLAN.md  LICENSE
├── main.py                     FastAPI app, lifespan, CORS, /healthz /readyz
├── worker.py                   ARQ ingestion worker
├── gunicorn.conf.py            prod serving
├── api/                        routes.py, schemas.py
├── core/                       config, auth, health, logging, observability, uploads
├── services/                   qa, retrieval, bm25, reranker, citations, document_processor,
│                               ingestion, vector_store, document_registry, session_memory,
│                               job_queue, evaluation, eval_gate
├── scripts/evaluate.py         batch RAGAS evaluator + quality gate
├── eval_dataset/               sample.pdf, sample_qa.jsonl (5 Q/A pairs)
├── tests/                      routes, qa, retrieval, auth_and_isolation, shared_state,
│                               observability, session_memory, document_processor, evaluation
├── frontend/                   Next.js app (components, lib/api|store|useChat, __tests__)
├── Dockerfile  docker-compose.yml  Caddyfile
├── requirements.txt            runtime deps
├── requirements-dev.txt        + pytest, fakeredis, ruff
├── ruff.toml  pytest.ini  .pre-commit-config.yaml  .gitattributes
├── .github/workflows/ci.yml
└── docs/superpowers/           historical Next.js frontend spec and plan
```

## Status

### Original v1 steps (all done)

- [x] **0–2** Contract files, scaffolding, schemas, registries
- [x] **3** Ingestion: `/upload`, `/documents*`, background ingestion, metadata-preserving chunking
- [x] **4** `/ask` with LCEL chain (409 while processing, 404 unknown)
- [x] **5** `/ask/stream` over SSE (`token` / `citations` / `sources` / `done` / `error`)
- [x] **6** RAGAS evaluation: `services/evaluation.py`, `/evaluate`, `scripts/evaluate.py`, sample dataset
- [x] **7** Frontend (originally Streamlit; now Next.js 14, see below)

### Beyond v1 (done; originally "out of scope")

- [x] Next.js 14 frontend with streaming, citations expander, document scope selector, dark/light mode, Vitest tests
- [x] Hybrid retrieval + cross-encoder reranking + `MIN_RELEVANCE_SCORE` no-answer guard
- [x] Citation verification (`unverified_citations`, `citations` SSE event); prompt requires ASCII `[file:page]`
- [x] API-key auth, per-user data isolation, per-user document and question limits
- [x] LLM resilience: timeout, retries, automatic fallback model
- [x] Pluggable shared state: Postgres registry, Redis sessions, ARQ ingestion worker, Chroma server mode
- [x] Observability: structured logs, Prometheus metrics, health/readiness probes, optional Sentry
- [x] Docker: multi-stage non-root image, CPU-only torch (11 GB → 3.6 GB), compose stack with Caddy HTTPS, pinned Chroma server
- [x] CI: lint + tests, frontend tests, Docker build + Trivy, RAGAS quality gate with `--fail-under`; `rag-quality` skips cleanly without the `GROQ_API_KEY` secret
- [x] Requirements split into runtime and dev files

### Docker verification (2026-12-20)

- [x] Stack starts on the existing images; api/postgres/redis healthy; `/readyz` reports database, redis and chroma ok
- [x] Through Caddy: frontend 200, `/v1/documents` 401 without key and 200 with key; probes and `/metrics` intentionally not exposed
- [x] Upload → worker ingestion → `/ask` and `/ask/stream` return cited answers
- [x] `docker compose restart`: documents (Postgres) and vectors (Chroma) persist
- [ ] Cold `docker compose down` then `up --build` from scratch (builds pass in CI; slow Debian mirror made a full local cold build impractical)

## Open items

Ordered by priority.

1. **Confirm the RAGAS gate passes.** `sample.pdf` was missing the citation-format fact that `sample_qa.jsonl` question 5 expects, so a correct "not specified" answer scored 0.0 and pulled mean faithfulness to 0.496 (< 0.50). The PDF now states it. *Not yet verified*: no judge scores were obtainable while the Groq daily quota (100 requests/day on `gpt-oss-120b`) was exhausted. Check the scheduled run on 2026-12-21 05:00 UTC (or trigger it manually). If it fails on 429s again, change the judge model or shrink the eval; if it passes, re-check threshold margins (`faithfulness=0.50`, `answer_relevancy=0.60`, consider 0.55) and re-calibrate after any model change.
2. **README polish (old Step 9).** Still missing: problem statement, Mermaid architecture diagram, `curl` examples for each endpoint, "why" decisions beyond the current design notes, sample RAGAS output, roadmap section.
3. **Streaming and citation quirks.**
   - `astream_answer` emits many empty `token` events (reasoning deltas from gpt-oss); skip empty deltas.
   - gpt-oss sometimes emits fullwidth `【file:1】` citations despite the prompt; `services/citations.py` does not handle them, so they may bypass verification.
   - The prompt's example `[report.pdf:3]` can be echoed back in answers and flagged as unverified.
4. **Caddy / compose hardening.** No per-key rate limiting (uploads and `/ask` spend Groq quota); no CSP header; `forwarded_allow_ips="*"` in `gunicorn.conf.py` is only safe while port 8000 stays unpublished; no healthchecks for chroma/worker; no resource limits (the api and worker each load their own embedding model).
5. **Reproducible builds.** Runtime dependencies are `>=` only; add a lock or constraints file (past breakages: opentelemetry, langchain-community).
6. **Housekeeping.** Eval script cannot write `eval_results/` when run inside the image as the non-root user (CI is unaffected).

## Verification checklist

```bash
# 1. Lint + unit tests (CI is authoritative; local Windows Application Control blocks pandas)
venv\Scripts\ruff check .
venv\Scripts\pytest tests/ -v

# 2. API boot + Swagger UI
venv\Scripts\uvicorn main:app --reload        # http://localhost:8000/docs

# 3. Ingest a PDF -> poll /v1/documents/{id} until ready
# 4. POST /v1/ask (needs a UUID session_id) -> answer + sources
# 5. POST /v1/ask/stream with curl -N -> live token frames, then sources, then done
# 6. Follow-up on the same session_id references the prior turn
# 7. python scripts/evaluate.py eval_dataset/sample_qa.jsonl --ingest eval_dataset/sample.pdf \
#      --fail-under faithfulness=0.50 answer_relevancy=0.60
# 8. POST /v1/evaluate scores a single query
# 9. cd frontend && npm test && npm run dev     # http://localhost:3000
# 10. docker compose up --build                 # https://localhost via Caddy; data survives restart
```

## Future ideas (not planned)

- Swap the LLM provider (one-line `ChatGroq` change; confirm first, see CLAUDE.md)
- GPU embedding inference (`--build-arg TORCH_INDEX=https://download.pytorch.org/whl/cu128`, `EMBEDDING_DEVICE=cuda`)
- Larger, multi-document RAGAS dataset so one question cannot swing the gate
- Chroma → Pinecone (metadata-filter semantics differ from namespaces; confirm first)

## Known risks

- **Groq free-tier limits** — ~100 requests/day per model; one RAGAS run spends a large share, hence schedule-only. RPM limits also apply to the pipeline.
- **RAGAS faithfulness is noisy and mis-scores refusals** — keep the dataset consistent with the document, and look at per-question scores before moving a threshold.
- **LangChain 1.x churn** — pinned to 1.x; verify import paths on any upgrade.
- **`opentelemetry-*` must stay `<1.46`** until FastAPI's native telemetry is compatible.
- **Single-process embedded Chroma** — a separate worker requires `CHROMA_HOST` (server mode).
- **SSE behind proxies** — Caddy is configured with `flush_interval -1`; any other proxy must disable response buffering.
- **Line endings** — `core.autocrlf=true` on the dev machine; PDFs are marked binary in `.gitattributes` so their xref offsets are not rewritten.
