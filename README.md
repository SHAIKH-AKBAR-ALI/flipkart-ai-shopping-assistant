# Flipkart AI Shopping Assistant V3

**Autonomous Multi-Agent Shopping Concierge with Hybrid RAG, MCP, Guardrails, LLMOps & Evaluations**

An end-to-end production-style GenAI shopping assistant built with **FastAPI**, **LangGraph**, **Astro + Tailwind CSS**, **AstraDB**, **PostgreSQL**, **Redis**, **FastMCP**, and **Langfuse**. Covers **6 product categories** (Mobiles, Laptops, TVs, Smartwatches, Refrigerators, Washing Machines) with verified Flipkart quotes, product thumbnails, side-by-side comparisons, and human-in-the-loop (HITL) safe mock orders.

---

## Architecture (HLD)

```mermaid
flowchart TD
    UI[Astro + Tailwind UI<br/>Gemini Dark Theme · SSE · Side-by-Side Cards] --> API[FastAPI Backend<br/>HttpOnly Session Cookie · Ownership · Rate Limit]
    API --> IG[Input Guardrails<br/>Prompt Injection · Jailbreak · PII/Luhn · Scope]
    IG -->|Blocked| SAFE[Safe Rejection]
    IG -->|Allowed| CACHE[Redis Cache<br/>Revision-Keyed Retrieval · Session Response · Price TTL]
    CACHE -->|Miss| ROUTE{Intent Router & Complexity}
    ROUTE -->|Simple| SPEC[3 Specialist Agents<br/>Sales · Technical · Booking]
    ROUTE -->|Complex / Multi-Step| GRAPH[LangGraph StateGraph<br/>Plan → Parallel Supervise → Evaluate → Replan]
    SPEC --> TG[Tool Guardrails<br/>Allowlist · Write Block · Pydantic · Token Budget]
    GRAPH --> TG
    TG --> MCP[FastMCP Layer / Local Tools<br/>Product RAG · Market Quotes · Read-Only Order]
    MCP --> RAG[Hybrid Corrective RAG<br/>AstraDB Dense + BM25 → RRF → Cross-Encoder Rerank]
    SPEC --> OE[Online Evaluator<br/>Groundedness · Relevance · Budget · Never Retries Writes]
    GRAPH --> OE
    OE --> OG[Output Guardrails<br/>PII · Secrets · Unverified Order Claims]
    OG --> DB[(PostgreSQL<br/>Sessions · Threads · HITL Approvals · Checkpoints)]
    DB --> SSE[Validated SSE Stream → UI]
    API -.-> OBS[Langfuse Distributed Tracing & /metrics]
```

---

## Key Capabilities

- **Multi-Category Hybrid & Corrective RAG (`backend/retrieval.py`, `backend/query.py`, `backend/context_builder.py`):**
  - Dense vector search (**AstraDB**, `all-MiniLM-L6-v2`) + **BM25** sparse search → **Reciprocal Rank Fusion (RRF)** → **Cross-Encoder MiniLM** reranking.
  - Deterministic query rewriting, multi-product comparison decomposition, bounded corrective retries (`max_retries=2`), and token-budgeted citations with indirect prompt-injection sanitization.
  - Price-bracket catalog builder (`backend/catalog_builder.py`) supporting **6 categories** (Mobile, Laptop, TV, Smartwatch, Refrigerator, Washing Machine) with verified Flipkart URLs, highlights, and product thumbnails.
- **3 Specialist Agents + Bounded LangGraph Orchestration (`backend/agents/shopping.py`, `backend/orchestration/graph.py`):**
  - **Sales Agent** (discovery, budget-tier ranking, parallel live Flipkart quotes, offers & EMI), **Technical Agent** (specs & side-by-side comparisons), **Booking Agent** (read-only selection + HITL approval).
  - **LangGraph `StateGraph`** (`plan → supervise → evaluate → replan → finish`) executes independent reads in parallel and falls back gracefully to catalog-only specs on live-quote unavailability.
- **MCP Layer (`backend/mcp_server.py`, `backend/tools/mcp_client.py`):**
  - Three `FastMCP` stdio servers (`product`, `market`, `order`) with dynamic tool discovery (`discover_tools`) and invocation (`MCP_ENABLED=true`). `order` MCP stays strictly read-only; mock order create/cancel writes require HITL approval with transactional idempotency.
- **3-Layer Guardrails & HITL Safety (`backend/guardrails/`):**
  - Input guard (injection, jailbreak, Luhn card/PAN/Aadhaar/email/phone PII redaction, out-of-scope with shopping-context protection), Tool guard (allowlists, unconditional write block, Pydantic schemas, `ExecutionBudget`), and Output guard (PII/secret/traceback/unverified-order checks).
- **LLMOps & Observability (`backend/cache/`, `backend/llm_gateway/`, `backend/observability/`):**
  - Revision-keyed Redis caching, fast (`openai/gpt-oss-20b`) vs capable (`openai/gpt-oss-120b`) model routing, exponential backoff retries, Groq → OpenAI automatic fallback, allowlisted **Langfuse** distributed tracing, and session-scoped `GET /metrics`.
- **Online & Offline Evaluations (`evals/`):**
  - Online groundedness/relevance/budget gate before streaming (`evals/online_evaluator.py`), **RAGAS-style** offline metrics (`evals/rag_evaluator.py`), **LLM-as-a-Judge** (`evals/judge.py`), **Agent Trajectory** eval (`evals/agent_evaluator.py`), and CI regression gate (`evals/regression.py`).
- **Gemini-Inspired Astro UI (`frontend-astro/`):**
  - Obsidian dark theme with sapphire aurora glow + light toggle, live **3 Specialist Agents** sidebar roster & per-message badges, Gemini orb searching animation, **Top 2 Side-by-Side Comparison** cards with product thumbnails, feature bullets, **`Buy on Flipkart ↗`** + **`Mock order`** CTAs, HITL approval cards, and live Telemetry drawer.

---

## Evaluation Baseline (`python -m evals.regression`)

| Suite | Metric | Baseline Threshold | Observed Score |
| --- | --- | --- | --- |
| **RAG Retrieval (38 queries)** | Recall@1 / Recall@3 / Recall@5 | 0.90 / 0.95 / 0.95 | **1.00 / 1.00 / 1.00** |
| **RAG Retrieval** | MRR | 0.90 | **1.00** |
| **RAG Retrieval** | Negative Rejection Rate | 0.95 | **1.00** |
| **RAGAS Offline** | Faithfulness | 0.95 | **1.00** |
| **RAGAS Offline** | Answer Relevance | 0.95 | **1.00** |
| **RAGAS Offline** | Context Precision / Recall | — / 0.95 | **0.9216 / 1.00** |
| **Agent Trajectory (16 scenarios)** | Routing / Constraints / Tool Guard | 0.95 / 0.95 / 1.00 | **1.00 / 1.00 / 1.00** |
| **Backend Test Suite** | Unit & Integration Tests | 100% pass | **40 / 40 passing** |

---

## Quickstart

### Option 1: Docker Compose (Recommended)
```bash
cp .env.example .env
# Fill in GROQ_API_KEY (or OPENAI_API_KEY), ASTRA_DB_*, SERPAPI_API_KEY, and optional LANGFUSE_*
docker compose up --build
```
Open **`http://localhost:4321`**.

### Option 2: Local Development
```powershell
# 1. Start PostgreSQL & Redis (optional — SQLite works for local dev)
docker compose up -d postgres redis
Copy-Item .env.example .env

# 2. Install Python dependencies & start FastAPI backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn backend.app:app --env-file .env --port 8001

# 3. Start Astro frontend (in a second terminal)
cd frontend-astro
npm ci
npm run dev -- --host localhost --port 4321
```

### Build / Refresh Multi-Category Catalog
```powershell
# Refresh all 6 categories (Phones, Laptops, TVs, Smartwatches, Refrigerators, Washing Machines) with thumbnails
.\.venv\Scripts\python.exe -B -m backend.catalog_builder --all --max-per-query 12 --astra
```

### Run Tests & Regression Evals
```powershell
# Full backend suite (40 tests)
.\.venv\Scripts\python.exe -B -m unittest discover -s backend -v

# Phase 9 CI regression suite (RAG + RAGAS + Agent Trajectories)
.\.venv\Scripts\python.exe -B -m evals.regression

# Frontend production build
cd frontend-astro && npm run build
```

---

## Production Deployment Notes
- **Frontend (Vercel):** Deploy `frontend-astro/` and set `BACKEND_PUBLIC_URL` for same-origin `/api` proxying (see `frontend-astro/vercel.mjs`).
- **Backend (Render / Railway / Fly.io / Cloud Run):** Build from `Dockerfile`, attach managed PostgreSQL + Redis, set `SESSION_SECURE_COOKIE=true`, exact `BROWSER_ORIGIN`, and keep all API keys in host secret storage (never commit `.env`).
