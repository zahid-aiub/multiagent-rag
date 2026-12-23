# Multi-Agent RAG Technical Assistant

A production-ready multi-agent Retrieval-Augmented Generation (RAG) assistant for **Java**, **Docker**, and **Databases**, built with **FastAPI**, **LangGraph**, **Qdrant** (hybrid dense + BM25 sparse search with RRF fusion and cross-encoder reranking), **Guardrails AI**, **Langfuse + OpenTelemetry**, **RAGAS**, **structlog**, **Streamlit**, and **Docker Compose**.

---

## Architecture

```mermaid
flowchart LR
    U["User"] --> UI["Streamlit Chat UI (:8501)"]
    UI -->|"POST /v1/chat"| API["FastAPI Service (:8000)"]

    subgraph API_BOX["API Service"]
        API --> MW["Middleware: W3C trace_id, timeouts, errors"]
        MW --> G["LangGraph Workflow"]
        G --> IG["Input Guardrails (Guardrails AI)"]
        G --> MGR["Manager Agent (Supervisor)"]
        G --> JA["Java Agent"]
        G --> DA["Docker Agent"]
        G --> DBA["Database Agent"]
        G --> SYNTH["Answer Synthesizer"]
        G --> OG["Output Guardrails (Guardrails AI)"]
        JA & DA & DBA --> RET["Hybrid Retriever + Cross-Encoder Reranker"]
        G --> CP[("SQLite Checkpointer (Session Memory)")]
    end

    RET -->|"Dense + BM25 Sparse, RRF"| Q[("Qdrant: kb_java / kb_docker / kb_database")]
    MGR & JA & DA & DBA & SYNTH & OG --> LLM["Configurable LLM Provider"]
    ING["Ingestion CLI (scripts/ingest.py)"] -->|"PDF / MD / HTML"| Q

    API -. "OTel spans + LangChain callbacks" .-> LF["Langfuse / OTLP"]
    API -. "Rotating JSON logs (PII/secret redacted)" .-> LOGS[("logs/app.log")]
    EVAL["Evaluation (scripts/evaluate.py)"] --> G
```

### Workflow Lifecycle

1. **Middleware** assigns (or propagates via `traceparent` / `X-Trace-Id`) a W3C 32-hex `trace_id`, binds it to `structlog` contextvars and the OpenTelemetry root span, and returns it in `X-Trace-Id` and the response payload.
2. **Input Guardrails** (`app/guardrails/input_guard.py`) enforce length limits, block prompt injection / jailbreaks and abusive toxicity, and mask PII before processing.
3. **Manager Agent** (`app/agents/manager.py`) condenses follow-up questions using conversation history and classifies intent into:
   - `route` → fans out in parallel via LangGraph `Send` to 1..N specialist agents (`java`, `docker`, `database`), capped at `MAX_HANDOFFS`.
   - `clarify` → asks a targeted clarifying question when ambiguous.
   - `out_of_scope` → politely declines unrelated queries.
4. **Specialist Agents** (`app/agents/specialist.py`) query their domain's Qdrant collection with hybrid search (dense + BM25 sparse via RRF) and FastEmbed cross-encoder reranking. Retrieved chunks pass through `context_guard` (neutralizing any instruction-like text) and are wrapped in `<document>` tags as untrusted data. If no relevant chunks pass `MIN_RELEVANCE`, the agent explicitly states so and labels any general-knowledge answer under `⚠️ General knowledge (not from the knowledge base)`.
5. **Synthesizer** (`app/agents/synthesizer.py`) merges multi-domain specialist responses into one cohesive answer while globally renumbering `[n]` citations.
6. **Output Guardrails** (`app/guardrails/output_guard.py`) redact leaked secrets/PII, attach warnings for destructive commands (`DROP TABLE`, `TRUNCATE`, `DELETE` without `WHERE`, `docker system prune -a`, `docker compose down -v`, `--privileged`), verify citation integrity + groundedness, and validate the response schema.

---

## Project Structure

```text
multi-agent-rag/
├── app/
│   ├── main.py                     # FastAPI app factory & lifespan
│   ├── config.py                   # pydantic-settings (all env vars)
│   ├── services.py                 # Composition root (Qdrant, encoders, reranker)
│   ├── api/                        # routes_chat, routes_admin, schemas, middleware
│   ├── agents/
│   │   ├── base.py                 # AgentSpec dataclass
│   │   ├── registry.py             # AgentRegistry
│   │   ├── manager.py              # Supervisor router + keyword fallback
│   │   ├── specialist.py           # Generic RAG specialist
│   │   ├── synthesizer.py          # Multi-agent merger + citation renumbering
│   │   ├── prompts.py
│   │   └── specialists/            # java.py, docker.py, database.py
│   ├── graph/                      # state, nodes, builder, memory (SQLite/Memory)
│   ├── rag/                        # loaders, chunking, embeddings, vectorstore, reranker, retriever, ingestion, citations
│   ├── guardrails/                 # input_guard, context_guard, output_guard, patterns, validators/
│   ├── llm/                        # provider-agnostic factory, token & cost accounting
│   └── observability/              # context (trace_id), structlog JSON logging, OTel + Langfuse tracing
├── ui/streamlit_app.py             # Streamlit chat UI
├── data/{java,docker,database}/    # Sample knowledge base (MD, HTML, PDF)
├── scripts/
│   ├── make_sample_pdfs.py         # Generates sample PDFs from scripts/pdf_sources/
│   ├── ingest.py                   # Idempotent Qdrant ingestion CLI
│   └── evaluate.py                 # Routing accuracy + RAGAS evaluation script
├── eval/
│   ├── dataset.jsonl               # 37 evaluation cases (single, multi, follow-up, clarify, OOS, injection)
│   └── reports/                    # Generated JSON + Markdown evaluation reports
├── tests/{unit,integration}/       # pytest suite (offline, no API keys needed)
├── docker/{api,ui}.Dockerfile
├── docker-compose.yml              # qdrant, api, ui, ingest; optional profiles: langfuse, ollama
├── .env.example
├── Makefile
└── pyproject.toml
```

---

## Quickstart (Local Development)

### Prerequisites
- Python **3.12** and [`uv`](https://docs.astral.sh/uv/)
- Docker + `docker-compose` (for Qdrant or full-stack deployment)
- An API key for your chosen LLM/embedding provider (default: `GOOGLE_API_KEY` for Gemini)

### 1. Install dependencies & configure `.env`

```bash
uv sync --python 3.12 --all-extras
cp .env.example .env
# Edit .env and set GOOGLE_API_KEY (or configure another provider via LLM_MODEL / EMBEDDING_MODEL)
```

### 2. Start Qdrant and ingest the sample knowledge base

```bash
docker-compose up -d qdrant
uv run python scripts/ingest.py
```

To regenerate the sample PDFs from `scripts/pdf_sources/`:

```bash
uv run python scripts/make_sample_pdfs.py
```

### 3. Run the API and Streamlit UI

```bash
# Terminal 1 — FastAPI (http://localhost:8000/docs)
uv run uvicorn app.main:app --reload --port 8000

# Terminal 2 — Streamlit UI (http://localhost:8501)
uv run streamlit run ui/streamlit_app.py --server.port 8501
```

### 4. Example API request

```bash
curl -s http://localhost:8000/v1/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "How do I Dockerize a Java Spring Boot app with PostgreSQL?"}' | jq
```

---

## Full-Stack Deployment (Docker Compose)

```bash
cp .env.example .env
# Set GOOGLE_API_KEY (and optionally LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY)

# 1. Start Qdrant, FastAPI API, and Streamlit UI
docker-compose up -d --build

# 2. Ingest the sample knowledge base into Qdrant
docker-compose --profile ingest run --rm ingest
```

Optional profiles:
- **Self-hosted Langfuse:** `docker-compose --profile langfuse up -d` (UI at `http://localhost:3000`)
- **Local Ollama:** `docker-compose --profile ollama up -d`

---

## Testing & Linting

All unit and integration tests run **fully offline** (in-memory Qdrant, deterministic hashing embeddings, scripted chat model) with no API keys required:

```bash
uv run pytest -q
uv run ruff check app scripts tests ui
```

---

## Evaluation

Run the evaluation suite against `eval/dataset.jsonl` (measures action accuracy, exact-set & per-agent routing precision/recall/F1, RAGAS faithfulness / answer relevancy / context precision / context recall, latency, and token cost):

```bash
# Offline smoke run (no external LLM/Qdrant needed)
uv run python scripts/evaluate.py --offline --skip-ragas

# Live evaluation with RAGAS (requires running Qdrant + ingested docs + LLM API key)
uv run python scripts/evaluate.py --min-action-accuracy 0.85 --min-routing-accuracy 0.80
```

Reports are written to `eval/reports/<timestamp>.json` and `eval/reports/<timestamp>.md`.

---

## Adding a New Specialist Agent

The architecture is registry-driven. To add a new domain (e.g., `kubernetes`):

1. Create `app/agents/specialists/kubernetes.py` exporting `SPEC = AgentSpec(name="kubernetes", ...)`.
2. Add `KUBERNETES` to `BUILTIN_SPECS` in `app/agents/specialists/__init__.py`.
3. Put Markdown, HTML, or PDF documentation in `data/kubernetes/`.
4. Run `uv run python scripts/ingest.py -d kubernetes`.

The Manager Agent's routing prompt, the LangGraph parallel fan-out, `/ready` checks, and the ingestion CLI automatically pick up the new specialist.
