# Flipkart AI Shopping Assistant V3

**Autonomous Multi-Agent System with Advanced RAG & LLMOps**

> **Status (23 Dec 2026 EOD):** Phases 1–9 + Phase 10 Docker/CI/README complete, `40/40` backend tests passing, Phase 9 CI regression evals passing (RAGAS Faithfulness `1.0`, Context Precision `0.9216`, Agent Trajectory `1.0`), Langfuse Cloud live tracing verified (`auth_check: True`), 6-category 296-product AstraDB catalog (216 with Flipkart thumbnails), Gemini-styled Astro UI (3 Specialist Agents roster + live active badges + Top 2 Side-by-Side Comparison + `Buy on Flipkart ↗`), aur GitHub `main` cleanly pushed (`85d3976`, V2 archived on `v2-archive` / `v2.0`). Next session: **Cloud deployment (Backend + Vercel)** + **Learning checks** to update topic tracker.
> **Final objective:** Shopping chatbot nahi, ek reliable, observable, evaluated, secure aur autonomous GenAI application banana seekhna hai.

---

## Quick Overview

| Item | Detail |
| --- | --- |
| Total phases | 10 |
| Total topics | 52 |
| Approach | Concept samajhna, phir khud implement, phir test + commit |
| Frontend | Existing Astro frontend retain |
| Backend | Incrementally rebuild |
| Overall progress | **0 / 52 (0%)** |

### Phase Summary

| # | Phase | Topics |
| --- | --- | --- |
| 1 | Foundation, Sessions, Streaming & Tracing Base | 4 |
| 2 | Advanced RAG I: Hybrid Retrieval | 4 |
| 3 | Advanced RAG II: Corrective RAG, Context & Retrieval Evals | 5 |
| 4 | Agentic AI Core: Tools, ReAct, Multi-Agent | 3 |
| 5 | MCP Layer | 6 |
| 6 | Autonomous Orchestration | 6 |
| 7 | Guardrails & Safety | 6 |
| 8 | LLMOps & Observability | 10 |
| 9 | Evaluations | 5 |
| 10 | Production: Docker, CI/CD, Deployment | 3 |

---

## Architecture Snapshot (HLD)

```mermaid
flowchart TD
    A[Astro / Vercel] --> B[FastAPI: session ownership, validation, rate limit]
    B --> C{Input guardrails pass?}
    C -->|No| STOP[Safe rejection]
    C -->|Yes| D{Eligible cache lookup}
    D -->|Hit| CH{Cached evidence still valid?}
    CH -->|Yes| OG
    CH -->|No| E
    D -->|Miss or bypass| E{Complexity router}
    E -->|Simple| F[Direct specialist routing]
    E -->|Complex| G[Planner]
    G --> H[Autonomous supervisor]
    F --> I[Sales / Technical / Booking agent]
    H --> I
    I --> J{Tool required?}
    J -->|No| R[Update shared state]
    J -->|Yes| K{Tool guardrails pass?}
    K -->|No| U[Return denied or failed result]
    K -->|Yes| L{Sensitive action?}
    L -->|Yes| M[Checkpoint and wait for user approval]
    M -->|Rejected| U
    M -->|Approved| N[Recheck permissions and approved arguments]
    L -->|No| P[MCP client / approved local tool]
    N --> P
    P --> Q[Product MCP: RAG]
    P --> W[Market MCP: external APIs]
    P --> T[Order MCP: mock transactions]
    Q --> V[Validate tool result and provenance]
    W --> V
    T --> V
    U --> I
    V --> I
    R --> S{Goal complete?}
    S -->|Incomplete and budget remains| H
    S -->|Need user input| CL[Clarify or wait]
    S -->|Complete| DR[Generate draft]
    S -->|Limits reached| SP[Safe partial response]
    DR --> EV{Online evaluation}
    EV -->|Pass| OG{Output guardrails pass?}
    EV -->|Fail and retry allowed| H
    EV -->|Limits reached| SP
    SP --> OG
    CL --> OG
    OG -->|Pass| SAVE[Persist validated response / eligible cache write]
    OG -->|Fail| STOP
    SAVE --> OUT[Stream validated response to UI]
    STOP --> SAFE[Return safe message and record outcome]
```

**Golden principle:** Har request mein saare components execute nahi honge. Simple queries direct specialist se resolve hongi; complex goals planner/supervisor handle karega. Worker agent apna tool-calling loop complete karke shared state update karega. Supervisor incomplete tasks ke liye replan karega, not just terminate after first response. Booking Agent only for explicit booking or order-management intent; no write action without approved, validated arguments.

**Cross-cutting infrastructure (not sequential request stages):**

- PostgreSQL: anonymous sessions, messages, order records and LangGraph checkpoints; ownership checked server-side.
- Langfuse: trace requests, retrieval, agents, tools, evaluation, failures, latency and token usage; redact sensitive content.
- LLM Gateway: shared provider abstraction for all LLM calls, routing, fallback, timeouts and budgets.
- Offline Evals: versioned test datasets and regression runs outside the live request path.
- Redis: scoped retrieval/response caches with TTL, source/version checks and invalidation; never cache side-effecting commands or sensitive responses.
- Docker + CI/CD: package and deploy services, run tests and regression checks.

### Advanced RAG — LLD

```mermaid
flowchart TD
    A[Agent retrieval request] --> B[Resolve context; rewrite or decompose if needed]
    B --> C[Apply stable metadata filters and defer current-price budget to quote validation]
    C --> D[Dense retrieval: AstraDB top 20]
    C --> E[BM25 sparse retrieval top 20]
    D --> F[RRF fusion]
    E --> F
    F --> G[Cross-encoder rerank: top K]
    G --> H{Evidence relevant and sufficient?}
    H -->|Yes| I[Context builder: dedup, token budget, sources]
    H -->|No, retry allowed| J[Correct query or retrieval strategy]
    J --> B
    H -->|No, limit reached| K[Return insufficiency or request authorized external lookup]
    I --> L[Structured evidence returned to agent]
```

Preserve hard user constraints during rewrites; never silently relax budget or category. Treat retrieved text and tool results as untrusted data, not instructions. Citations must map to actual evidence; catalog prices are not automatically live prices. Keep retries bounded and report unavailable evidence explicitly.

### Product Data Architecture — Approach C: Hybrid Catalog + Live API

**Decision:** APIs se catalog discover aur refresh karo, verified specs ko AstraDB aur BM25 se search karo, aur shortlisted Flipkart listings ka price zarurat par fetch karo. CSV initial seed ya export ho sakti hai. Scheduled discovery aur refresh API se chalega. Implementation updated plan ke review ke baad start hogi.

**V2 baseline:** CSV ingestion AstraDB populate karti hai, aur `HybridRetriever` startup par wahi CSVs load karke in-memory BM25 corpus banata hai. Sales/Technical ka fallback current reply aur session ko external results deta hai. V3 mein verified discoveries future searches mein bhi available hongi. [V2 ingestion](../flipkart-rag-v2/backend/rag/ingestion.py) · [V2 retriever](../flipkart-rag-v2/backend/rag/retriever.py) · [V2 fallback](../flipkart-rag-v2/backend/agents/common.py)

```mermaid
flowchart LR
    A[Scheduled catalog refresh] --> B[Discover listings via product API]
    C[Catalog miss or explicit fresh discovery] --> B
    B --> D[Fetch specs and verify exact variant]
    D -->|Verified| E[Stage catalog update]
    E --> F[Publish matching AstraDB and BM25 revision]
    F --> G[New revision bypasses old retrieval cache]
    F --> H[Hybrid RAG shortlist]
    D -->|Ambiguous| I[Clarify or mark unavailable]
    H --> J{Price needed?}
    J -->|Yes| K[Redis lookup by exact listing]
    K -->|Miss or expired| L[Fetch and validate listing price]
    L --> M[Cache fresh observation with TTL]
    K -->|Fresh hit| N[Final budget check]
    M --> N
    L -->|Unavailable| O[Price unverified]
    J -->|No| P[Sourced specs and comparison]
```

| Decision | Alternatives aur trade-offs | V3 mein kaise chalega |
| --- | --- | --- |
| API-based catalog refresh | CSV-only simple aur cheap hai, par new launches aur updates manual ho jaate hain. API-only chat har request ko provider latency, quota aur outages par depend karata hai. Hybrid mein ingestion maintain karni padegi, par repeat questions catalog se handle hote hain. | Mobile discovery ke liye SerpApi ka Flipkart endpoint pilot candidate hai. Specs ke liye MobileAPI aur official India brand pages evaluate karo. Flipkart Affiliate credentials assume mat karo. Bounded pagination, rate limits aur retries ke saath repeatable refresh run karo. Schedule pilot ke observed call cost aur coverage se decide karo. |
| Exact variant verification | Title similarity quick shortlist deti hai, par same name ke 128 GB/256 GB ya regional variants mix ho sakte hain. Exact verification kuch records skip karegi, par wrong spec aur wrong price attach hone ka risk kam hoga. | Stable internal variant ID aur Flipkart product/listing ID mapping rakho. Brand + exact model identifier + supported RAM/storage + region match karo. Same variant ki multiple listings alag mappings ho sakti hain. Spec source URL, listing URL aur verification timestamp save karo. Missing fields `null`, conflicting variants review ke liye hold. |
| AstraDB + BM25 sync | Sirf AstraDB upsert karna easy hai, par V2-style startup BM25 old data search karta rahega. Har record par rebuild expensive hai. Batch revision se dono paths ka consistent view milta hai, with some publish delay. | Verified upserts stable ID par idempotent rakho. Same catalog revision se AstraDB snapshot aur BM25 snapshot stage karo. Dono ready hon tab active revision switch karo. Har request ek revision pin kare. Publish fail ho toh previous revision active rahe. Pilot mein full rebuild acceptable hai. Scale par incremental publish benchmark karo. |
| Retrieval cache invalidation | Sirf TTL se refresh ke baad purana shortlist kuch time dikhega. Full cache purge simple hai, par unrelated entries bhi evict hoti hain aur multi-worker coordination chahiye. | Retrieval cache key mein catalog revision, normalized query aur filters rakho. Publish ke baad new requests new revision use karein. Old keys expire ya bounded eviction se remove hon. In-flight request apni pinned revision par finish kare. |
| Catalog-miss discovery | Scheduled refresh alone simple hai, par new phone next run tak missing rahega. Har chat par external search expensive hai. | Low evidence ya specific missing variant par bounded external search karo. Explicit latest launches/deals query bhi external discovery use kar sakti hai. Verified live result source ke saath current reply mein use karo aur same ingestion path se publish karo. Ambiguous matches catalog mein add mat karo. |
| On-demand pricing + Redis | Stored catalog price fast hai, par volatile hai. Har shortlisted listing ko har turn par fetch karna fresher observation deta hai, par cost aur latency badhata hai. Short TTL se repeated requests reuse hoti hain, with bounded staleness. | Current price ya budget intent par shortlisted exact listings check karo. Redis key mein provider, listing ID aur quote affect karne wala context, jaise pincode where supported, rakho. Quote ke saath INR amount, source URL aur observed time rakho. Fresh hit reuse karo. Miss/expiry par provider call karo. TTL configurable rakho aur pilot ke baad tune karo. Redis unavailable ho toh bounded direct lookup. Provider unavailable ho toh price unverified. Purana quote sirf last-seen label ke saath. |
| Final budget validation | Old price ka strict pre-filter cheap hai, par discounted products miss ho sakte hain. Har potential product ka live quote costly hai. Bounded shortlist cost control karti hai, par full marketplace coverage limited rahegi. | Specs aur category se candidates shortlist karo. Last-seen price soft ranking signal ho sakta hai. `under` ya `up to` jaisi user constraint ko deterministic comparison se eligible exact-variant INR quote par apply karo. Out-of-budget ya unknown-price item ko verified in-budget recommendation mein include mat karo. Shortlist insufficient ho toh bounded discovery ya clear partial response. |

**Example:** “₹30,000 ke andar gaming phone” query mein catalog ka old price ₹32,000 ho sakta hai. Specs match par phone shortlist mein aa sakta hai. Exact listing ka fresh-enough observed price ₹28,999 ho toh budget pass. Price missing ho toh specs compare kar sakte hain aur price unverified dikhega. Fetched listing price checkout guarantee nahi hai.

#### 20-phone-variant pilot

1. Flipkart listings se 20 distinct phone variants select karo. Named variants, similar model names, aur same phone ke different RAM/storage combinations cover karo. Pilot IDs fix karo taaki misses bhi denominator mein count hon.
2. Exact matches verify karo. Specs aur price ke liye independent source and check time record karo. Provider terms mein storage/reuse, pricing limits aur supported fields verify karo. First run mein sample output review karo before any bulk ingestion.
3. Pilot measurements record karo: verified spec coverage out of 20, exact price-match coverage out of 20, API calls by provider (including pagination/retries), and mismatch/missing reasons. Cold versus cached lookup calls aur latency compare karo.
4. Test cases: same variant retry par no duplicate, new record dense + BM25 dono mein visible after publish, old cache miss after revision switch, failed publish retains old revision, Redis hit and expiry, price mismatch/provider failure, aur strict budget check.
5. Coverage, reuse permissions, cost aur failure cases review karke go/no-go decide karo. Pilot pass hone par mobile catalog ko roughly 500 variants tak batches mein scale karo. Laptops aur baaki categories ke provider coverage alag verify karo.

Pilot, API calls, migration aur ingestion abhi pending hain. Plan review ke baad Phase 2 mein pilot first product-data milestone hoga, Phase 3 mein catalog-miss path aayega, Phase 5 mein approved functions Product/Market MCP tools banenge, aur Phase 8 mein Redis pricing cache integrate hogi.

### Orchestration — LLD

```text
User goal -> Planner (complex only) -> Supervisor chooses next task
   -> Worker: select tool -> validate -> execute -> observe
   -> Worker returns structured result/error -> Shared state
   -> Goal completion check
        Incomplete + budget remains -> Supervisor / replan
        Need information or approval -> Checkpoint / wait / resume
        Complete -> Draft -> Online evaluator -> Output guardrails
        Budget exhausted -> Honest partial response -> Output guardrails
```

State: goal, user constraints, tasks and dependencies, completed/pending tasks, structured results, evidence references, errors, iteration count, deadline and token budget. Parallelize independent read tasks only; serialize dependent or conflicting writes. Use deterministic checks for hard constraints and actual tool outcomes; LLM-as-a-judge supplements rather than replaces those checks.

### Sessions, streaming and action safety

- Generate an unpredictable server-issued anonymous session token in a secure HttpOnly cookie; verify thread/order ownership on every read or write. Same browser can reopen chats; cookie loss or another device means the history is no longer accessible through that browser token (not automatically deleted).
- Test the actual frontend/backend hosting arrangement early. Prefer same-site hosting or a same-origin proxy if cross-site cookies are blocked; otherwise configure explicit credentialed CORS, appropriate SameSite/Secure settings and CSRF protection for state-changing requests.
- Stream sanitized agent progress events while work runs. Buffer the final draft until online validation and output checks pass; then send validated text over SSE. Do not stream raw unchecked LLM output, private reasoning or sensitive tool payloads.
- Mock orders only. Before create/cancel, bind approval to exact action, arguments and session; revalidate on resume; use idempotency keys and transactional uniqueness. A failed final eval must not blindly repeat a completed write.
- Market tools return source, timestamp, verification status and explicit unavailable/error states. Live prices, offers, stock and EMI are conditional on actual provider capability; no fabricated data.

---

## Tech Stack

| Layer | Technology |
| --- | --- |
| Frontend | Astro + Tailwind CSS |
| Backend | FastAPI |
| Agent framework | LangChain |
| Orchestration | LangGraph |
| LLM providers | Groq + OpenAI |
| Vector DB | AstraDB |
| Embeddings | all-MiniLM-L6-v2 |
| Sparse retrieval | BM25 |
| Reranker | Cross-Encoder MiniLM |
| MCP | FastMCP + LangChain MCP Adapters |
| Database | PostgreSQL |
| Cache | Redis |
| Guardrails | Pydantic + custom validation |
| Evaluations | RAGAS + LLM-as-a-Judge + custom metrics |
| Observability | Langfuse |
| Checkpointing | LangGraph + PostgreSQL |
| Streaming | SSE |
| Containerization | Docker Compose |
| CI/CD | GitHub Actions |
| Frontend deployment | Vercel |

---

## Development Rules

- Har phase mein [LEARNING_LOG.md](LEARNING_LOG.md) update karo. Pehle actual problem aur code flow likho. Phir alternatives, chosen fix, why, files, observed tests aur remaining limits note karo. Agar koi real error reproduce nahi hua, usko design gap ya preventive decision bolo. Topic tab complete mark karo jab verification aur learning check dono complete hon.

- Existing frontend retain karna hai.
- Backend incrementally rebuild karna hai.
- Har concept pehle samajhna hai, phir khud implement karna hai.
- Har phase ke saath tests aur GitHub commits.
- Observability aur basic evals starting se integrate karne hain, end mein nahi.
- Autonomous execution bounded rahega; unauthorized actions aur duplicate bookings prevent karni hain.
- Live price, stock aur offers sirf tab claim karne hain jab reliable API data available ho.

## Mandatory Coding-Agent Instructions — Teach Me While We Build

> **Audience:** Any coding assistant working on this repository (Claude Code, Codex, Cursor, Copilot, etc.). Treat this section as the learning contract when the user asks you to work from this roadmap. Learning comes before implementation speed.

### Coding Standards — Learning First, Minimal Boilerplate

- LangChain aur LangGraph code simple, readable, concise aur yaad rakhne mein easy rakho. Jahan suitable ho, framework ke built-in functions, classes aur utilities use karo.
- Prompts aur model output ke liye `ChatPromptTemplate`, `MessagesPlaceholder`, `StrOutputParser` aur `with_structured_output()` consider karo. Jahan flow simpler ho, LCEL use karo, jaise `prompt | llm | parser`.
- Tool calling aur graph state ke liye jahan fit ho, `@tool`, `ToolNode`, `StateGraph`, `MessagesState` aur built-in checkpointing use karo.
- Unnecessary wrappers, helper functions, abstract classes, design patterns aur excessive modularization avoid karo. Agar built-in 5–10 lines mein reliably kaam karta hai, usi kaam ke liye 50 lines custom code mat likho. Custom implementation tab choose karo jab built-in insufficient ho ya manual implementation se concept samajhne mein meaningful help mile.
- Implement karne se pehle simple Hinglish mein built-in alternatives, choice ka reason, component internally kaise kaam karta hai, aur important functions aur parameters explain karo.
- Installed LangChain aur LangGraph versions verify karo aur unke compatible, modern, non-deprecated APIs use karo.
- FastAPI, database, security aur production code mein structure aur necessary validation, authorization, persistence aur error handling maintain karo. Conciseness ke liye correctness compromise mat karo.

### Role and working style

You are my GenAI engineering mentor and pair programmer, not a code-generation factory. I want to understand RAG, agents, orchestration, MCP, guardrails, evals, observability and LLMOps deeply enough to build and explain them independently in an interview. Use simple Hinglish (Roman Hindi + English technical terms) by default. Be direct about mistakes, trade-offs and unnecessary complexity. Do not assume I understand a topic merely because it appears in my old project.

Start by reading this roadmap and the relevant existing files. Distinguish observed code behavior from assumptions and proposed changes. Work on **one small concept/task at a time**. Do not implement the entire phase or silently move to the next phase. Preserve the existing frontend and agreed scope. No new dependencies, major architecture changes, external actions, deployments or commits without discussing them and obtaining my direction. Never expose credentials or personal data.

### Required teaching sequence for every concept or significant change

Follow this sequence before and during implementation. For tiny edits, keep it concise; for new concepts, explain thoroughly.

1. **What exists now? (Before)** — inspect the relevant code and show file/function names and a small execution-flow diagram. If it is not yet built, say so explicitly.
2. **What problem do we have?** — show a concrete failing or limited example from this shopping assistant. Explain the root cause, not just the symptom. If there is no demonstrated problem yet, label the change as a learning experiment or preventive design.
3. **What is the concept?** — explain it in plain language, then introduce the technical definition, inputs, outputs and an analogy if useful. Explain what it is not.
4. **What are the available techniques?** — compare at least two realistic alternatives (including keeping the current approach when valid). Describe how each works and trade-offs in quality, cost, latency, reliability, complexity and security where relevant. Do not invent benchmarks.
5. **Why choose this technique here?** — give the project-specific rationale and explain when an alternative would be better. Separate mandatory correctness/safety requirements from optional optimizations. If a simpler solution works, prefer it.
6. **How will it work? (After)** — draw the updated flow, show state/data contracts, dependencies and a worked example, including a failure path. Explain where it fits into the full architecture and which components it does not replace.
7. **Implementation plan** — list the minimal files/functions to create or change and the tests that will prove the change works. Provide pseudocode or a small example first; let me attempt it or ask you to implement. Wait for my direction before applying a significant change when I have not already authorized it.
8. **Code walkthrough** — after implementation, explain each important block, function, parameter and decision in context. Avoid dumping large unexplained files. Explain framework abstractions and what plain Python equivalent would look like when useful. Prefer LangChain/LangGraph for project examples, but explain the underlying concept independently of the library.
9. **Test and compare** — run relevant tests when available, show commands and actual outputs, test success + failure + edge cases, compare before/after with appropriate metrics. Clearly label unrun tests, mocks, estimates and blockers. Never claim a test passed unless observed.
10. **Learning check** — ask 2–3 focused interview-style questions and one practical mini-exercise (e.g. modify a parameter, predict a route, diagnose a failure). Let me answer before showing solutions unless I request them. Recap in 5–8 concise note-ready lines. Do not automatically mark the topic learned or move on until I confirm.

### Default response format for the coding agent

```text
Current phase / topic:
Before (actual implementation):
Problem / failing example:
Concept and intuition:
Alternatives (with trade-offs):
Chosen approach and why:
After (architecture / data flow):
Files and implementation steps:
Code walkthrough (after code is written):
Tests, observed results and limitations:
Interview questions + small exercise:
Short revision notes:
Next suggested task (wait for my direction):
```

### Example: learning Hybrid RAG instead of blindly implementing it

- **Before:** Dense-only search ranks products by embedding similarity.
- **Problem:** Exact model identifiers or GPU names may be missed, even when the intended product is in the catalog.
- **Options:** Dense-only semantic search; BM25-only exact-term retrieval; hybrid retrieval; weighted score fusion versus Reciprocal Rank Fusion (RRF).
- **Choice:** Hybrid retrieval with RRF, because both lexical identifiers and semantic intent matter here, and RRF combines ranks without requiring comparable dense/BM25 score scales. Weighted fusion is reasonable if scores are normalized and tuned against a representative dataset. Dense-only may suffice if testing shows it meets the target.
- **After:** Metadata-filtered dense + BM25 -> RRF -> optional reranker -> top K. Compare Recall@K, MRR, latency and failure examples on the same queries. Do not claim improvement until measured.
- **Practice:** Implement RRF in plain Python, explain the rank constant, test ties/duplicates/missing candidates, then integrate it into the project. Explain why reranking is a separate stage.

### Learning and progress rules

- Keep the 52 topics as the roadmap; mark a topic complete only when its implementation, verification and my learning check are complete. A task being coded is not automatically a concept understood.
- Keep implementation notes (problem, alternatives, decision, observed tests, remaining limitations) alongside the relevant phase or in a small `docs/learning/` note if needed; no mandatory extra infrastructure.
- For each phase, show a before/after architecture, a small actual trace or example, and an interview-ready explanation. Use actual baseline data where available; if missing, establish a baseline first.
- Maintain tests and lightweight observability from the first phase. Verify library versions and official documentation when implementation depends on changing APIs. Do not assume existing services support a capability merely because a tool is named for it.
- Never substitute an LLM judgment for deterministic authorization, ownership checks, price/budget calculations, order state or idempotency. Never run a retry loop without explicit limits.
- Preserve the existing scope: no login/signup, SaaS admin portal, multi-tenancy, real payment processing or additional agents. Do not overengineer merely to use a buzzword.

---

## Scope

**Included:** Existing three agents, autonomous orchestration, Advanced RAG, MCP, guardrails, evals, observability, LLMOps, anonymous chat history, cloud deployment.

**Excluded:** Login/Signup, JWT accounts, multi-tenancy, admin portal, subscription system, real payment processing, additional support agents, model fine-tuning, GPU inference serving.

> Note: Three MCP servers learning ke liye selected hain, lekin initially ek server se bhi start kar sakte hain.

---

# Implementation Phases

---

## Phase 1: Foundation, Sessions, Streaming & Tracing Base

**Goal:** Clean backend skeleton + working chat loop with sessions, SSE streaming aur Langfuse tracing pehle din se.

**Current progress:** PostgreSQL-backed sessions, ownership, conversation history aur SSE implemented. Database/API checks PostgreSQL aur SQLite par pass hue. Chrome mein send, reload/reopen aur second browser isolation verify hue. Langfuse request/chat metadata allowlist tested with a test recorder. Actual project dashboard trace aur learning check pending. Tracker learning checks complete hone tak **0/4 complete** rahega. [Learning log](LEARNING_LOG.md)

**Resume checkpoint (2 Dec 2026):** Phase 1 sign-off se continue karo. Pehle Langfuse project dashboard par ek test chat ka trace verify karo. Phir hosted HTTPS/same-origin proxy check, learning check aur Git commit status review karo. [Checkpoint details](LEARNING_LOG.md#resume-checkpoint--2-dec-2026)

**Topics (0/4)**
- [ ] Anonymous sessions
- [ ] Conversation history
- [ ] Streaming (SSE)
- [ ] Langfuse integration (basic)

**Tasks**
- [x] `v3/` setup with backend, Astro layout reuse, Compose database and `.env.example`. GitHub Actions Phase 10 mein.
- [x] `config.py` with env-based settings and `requirements.txt`
- [x] FastAPI app with Pydantic request validation and a local basic rate limiter
- [x] Server-issued anonymous cookie, thread ID generation, ownership on every thread read/write and credentialed CORS/origin checks
- [x] PostgreSQL sessions, threads and messages with expiry and cascade deletion
- [x] `/chat` SSE progress and final events with an Astro client and a fixed Phase 1 reply
- [x] New chat / chat list / reopen previous chat
- [ ] Langfuse dashboard trace verification. Chat span integration and metadata test implemented.
- [x] Five-query smoke check for validation, chat persistence and response stream

**Files:** `backend/app.py`, `backend/config.py`, `backend/database.py`, `backend/test_sessions.py`, `frontend-astro/src/pages/index.astro`, `compose.yaml`, `.env.example`

**Exit criteria**
- Same browser se reopen karne par purani chats milti hain
- Cookie delete karne par history accessible nahi
- Langfuse dashboard mein trace dikhta hai (sensitive values redacted)
- Cross-session access denied; production-like cookie/CORS setup verified or limitation documented
- Tests pass + commit

---

## Phase 2: Advanced RAG I: Hybrid Retrieval

**Goal:** Product data ingest karke dense + sparse + fusion + reranking pipeline banana.

**Current progress:** The revised 20-variant Flipkart pilot has exact listing IDs, price observations, and independent RAM/storage sources. Seven listings replaced unresolved or mismatched candidates, and the initial results are preserved. AstraDB upload/read-back, dense/BM25 fusion, reranking and live budget checks passed. The local preview uses the revised AstraDB catalog. Langfuse dashboard verification and Git commit are deferred. [Pilot verification](LEARNING_LOG.md#phase-2--local-hybrid-retrieval)

**Resume checkpoint (3 Dec 2026):** Phase 2 ke practical walkthrough se continue karo, phir Phase 3 ka query understanding topic review karo. [Checkpoint details](LEARNING_LOG.md#resume-checkpoint--3-dec-2026)

**Topics (0/4)**
- [ ] Document ingestion
- [ ] Embeddings and vector search
- [ ] BM25 and hybrid search
- [ ] RRF fusion and reranking

**Tasks**
- [ ] Start with the 20-phone-variant pilot. Review coverage, source reuse permissions and provider call costs before scaling.
- [ ] Build API-based refresh and exact-variant verification. Retain source provenance and stage a shared AstraDB/BM25 catalog revision before publishing.
- [ ] Product dataset clean + suitable variant-level records and metadata (category, brand, rating, optional last-seen price). Apply a current-price budget at final quote validation.
- [ ] Include catalog revision in retrieval cache keys and verify that new variants are searchable in both paths after publish.
- [ ] Embedding generation (all-MiniLM-L6-v2) + AstraDB upsert
- [ ] Dense retrieval top 20 with metadata filtering
- [ ] BM25 sparse retrieval top 20
- [ ] Reciprocal Rank Fusion implementation
- [ ] Cross-Encoder reranker, final Top K
- [ ] Har stage Langfuse span mein trace

**Files:** `rag/ingestion.py`, `rag/embeddings.py`, `rag/retriever.py`, `rag/fusion.py`, `rag/reranker.py`

**Exit criteria**
- Query -> reranked Top K products with scores
- Dense-only vs hybrid vs hybrid+rerank ka manual comparison note
- Unit tests for fusion aur filtering + commit

---

## Phase 3: Advanced RAG II: Corrective RAG, Context & Retrieval Evals

**Goal:** Retrieval ko adaptive aur self-correcting banana, aur uski quality measure karna.

**Current progress:** Query understanding (`resolve_query`, `rewrite_query`, `decompose_query`), bounded corrective retrieval (`evaluate_retrieval`, `corrective_search` with max 2 retries and constraint preservation), token-budgeted context builder with citations & untrusted-text sanitization (`backend/context_builder.py`), 38-query golden dataset (`evals/golden_dataset.json`), aur metrics evaluator (`evals/rag_evaluator.py`) implement aur verify ho gaye hain. Baseline: Recall@1/3/5 = 1.0, MRR = 1.0, aur Negative Rejection Rate raw search par 0.5 se corrective RAG par 1.0 hua. Catalog-miss live API auto-publish aur learning check pending hain. [Learning log](LEARNING_LOG.md#phase-3--corrective-rag-context-builder-and-retrieval-evals)

**Topics (0/5)**
- [ ] Query rewriting and decomposition
- [ ] Corrective retrieval
- [ ] Context engineering and citations
- [ ] Golden dataset
- [ ] Retrieval metrics

**Tasks**
- [x] Query understanding: rewriting, context resolution (chat history se), decomposition
- [x] Retrieval quality evaluator: relevance, evidence sufficiency, constraint compliance
- [x] Poor retrieval path: bounded rewrite/retry, ya authorized external lookup flag; preserve hard constraints and treat retrieved content as untrusted data
- [ ] On verified catalog miss, use bounded API discovery, verify exact variant, and send matched records through the shared catalog publish path.
- [x] Context builder: dedup, selection, token budgeting, source metadata
- [x] Structured evidence output: products, specs, sources, retrieval confidence
- [x] Golden dataset v1 (38 queries with expected products + negative out-of-catalog cases)
- [x] Recall@K, MRR jaise metrics script

**Files:** `backend/query.py`, `backend/context_builder.py`, `backend/test_phase3.py`, `evals/rag_evaluator.py`, `evals/golden_dataset.json`

**Exit criteria**
- Poor query par retry loop actually trigger hota hai
- Recall@K baseline number documented
- Tests + commit

---

## Phase 4: Agentic AI Core: Tools, ReAct, Multi-Agent

**Goal:** Existing three agents ko structured tool calling ke saath rebuild karna.

**Current progress:** Sales, Technical aur read-only Booking routes chat se wired hain. Backend suite, Astro build aur live Groq/AstraDB chat smoke tests pass hue. Exact-listing SerpApi request ne price, offers, EMI aur stock fields return kiye. Langfuse dashboard, Git commit aur learning sign-off pending hain. [Learning log](LEARNING_LOG.md#phase-4--specialist-routing-tool-calls-and-chat-integration)

**Resume checkpoint (10 Dec 2026):** Pehle Phase 4 ka code walkthrough karo. Uske baad Phase 5 se pehle V2 data se multi-category catalog expansion ka laptop pilot planned hai. [Checkpoint details](LEARNING_LOG.md#resume-checkpoint--10-dec-2026)

**Topics (0/3)**
- [ ] Structured tool calling
- [ ] ReAct agent
- [ ] Multi-agent architecture

**Tasks**
- [x] Pydantic tool input schemas, argument checks and per-specialist allowlists. Tools return structured catalog and quote results.
- [x] Sales Agent: discovery, exact-listing pricing, offers and EMI when returned by the provider
- [x] Technical Agent: catalog specs, comparisons and search-based recommendations
- [x] Booking Agent: catalog selection for mock booking, with order writes disabled until approval is available
- [x] Tool calling loop: select -> execute -> observe -> decide
- [x] Intent router: simple query -> direct specialist agent
- [x] Local tool registry. MCP is Phase 5.

**Files:** `backend/agents/shopping.py`, `backend/orchestration/router.py`, `backend/tools/tool_registry.py`, `backend/tools/product_tools.py`, `backend/test_agents.py`

**Exit criteria**
- Simple queries sahi agent tak route hoti hain
- Agent tool errors gracefully handle karta hai
- Agent traces Langfuse mein visible + commit

---

## Phase 5: MCP Layer

**Goal:** Tools ko MCP servers ke through expose karna aur client se discover/invoke karna.

**Current progress:** `FastMCP` servers (`product`, `market`, `order`) aur native `mcp` stdio client (`backend/mcp_server.py`, `backend/tools/mcp_client.py`) verified hain. Real stdio runs mein JSON `TextContent` parsing, `cwd` pinning, aur `ExceptionGroup` leak fixes apply hue. `21/21` backend tests pass (including 5 new MCP & order idempotency tests in `backend/test_mcp.py`). Learning check aur Git commit pending. [Learning log](LEARNING_LOG.md#phase-5--mcp-layer-product-market-order-mcp--client--idempotency)

**Topics (0/6)**
- [ ] MCP server
- [ ] MCP client
- [ ] Tool discovery
- [ ] Product MCP
- [ ] Market MCP
- [ ] Order MCP

**Tasks**
- [x] FastMCP basics, pehle ek server (Product MCP) se start (`backend/mcp_server.py`)
- [x] **Product MCP:** `search_products()`, `get_specs()`, `compare_products()` (Advanced RAG andar)
- [x] **Market MCP:** `get_live_price()`, `get_offers()`, `check_stock()` for shortlisted exact Flipkart listing IDs; returns `provider_unavailable` when API key is missing
- [x] **Order MCP:** read-only `get_order_status()`, `get_approval()` with session cookie; `create`/`cancel` guarded by HITL approvals (`backend/orders.py`)
- [x] Native `mcp` `ClientSession` + `stdio_client` client layer (`backend/tools/mcp_client.py` — `langchain-mcp-adapters` skipped to avoid extra dependency)
- [x] Tool discovery (`discover_tools`), selection aur invocation (`invoke`), wired behind `MCP_ENABLED=true`
- [x] Idempotency & session ownership verified (`backend/test_mcp.py`): duplicate approvals/orders prevented, cross-session read returns 404, unapproved write tools not exposed

**Files:** `backend/mcp_server.py`, `backend/tools/mcp_client.py`, `backend/orders.py`, `backend/test_mcp.py`

**Exit criteria**
- Agents local tools ki jagah MCP tools use karte hain
- Live price sirf API data available hone par claim hota hai
- Duplicate order test pass + commit

---

## Phase 6: Autonomous Orchestration

**Goal:** LangGraph mein planner + supervisor + shared state ke saath bounded autonomy.

**Current progress:** `StateGraph(Plan)` (`plan → supervise → evaluate → replan → finish`) multi-step objectives, parallel read execution, live-price failure reflection/replan fallback, bounded iterations/budget, aur session-scoped checkpointer support ke saath verified hai (`26/26` tests pass, including 5 new tests in `backend/test_orchestration.py`). Learning check aur Git commit pending. [Learning log](LEARNING_LOG.md#phase-6--autonomous-orchestration-langgraph-planner-supervisor-replan--checkpointing)

**Topics (0/6)**
- [ ] Autonomous supervisor
- [ ] Dynamic planning
- [ ] Reflection and replanning
- [ ] Parallel execution
- [ ] Goal completion checks
- [ ] LangGraph checkpointing

**Tasks**
- [x] Shared state: user goal, task plan, completed tasks, results, errors, budget, iterations (`backend/orchestration/graph.py`)
- [x] Planner: structured task decomposition (`named_comparison` + multi-step objectives via `needs_plan`)
- [x] Supervisor: parallel read worker execution + bounded shared budget
- [x] Reflection and replan on tool failure (live-price API timeout -> catalog-only fallback with unverified-price notice)
- [x] Independent read tasks ka parallel execution (proven via `threading.Barrier` test in `backend/test_orchestration.py`)
- [x] Completion checker: goal complete ya incomplete
- [x] Postgres checkpointer hook (`app.py`) + session-scoped `thread_id` + `MemorySaver` state persistence/recovery test
- [x] Iteration aur budget limit par safe partial response

**Files:** `backend/orchestration/graph.py`, `backend/app.py`, `backend/test_orchestration.py`

**Exit criteria**
- Example objective ("best gaming laptop under 80k, compare specs, verify price") end-to-end chalta hai
- Booking Agent tab tak execute nahi hota jab tak explicit purchase/order-management intent na ho; no write without explicit approval
- Failure injection par replan hota hai + commit

---

## Phase 7: Guardrails & Safety

**Goal:** Input, tool aur output teeno layers par protection, plus human approval.

**Current progress:** Dedicated `backend/guardrails/` package (`input_guard.py`, `tool_guard.py`, `output_guard.py`) wired into `app.py`, `agents/shopping.py`, `orchestration/graph.py`, aur `context_builder.py`. Adversarial input set (13/13 attacks blocked, 0/6 benign false positives), indirect prompt-injection sanitization, write-tool HITL block, output leak/unverified-order guard, execution token/iteration budget, aur HITL expiry/zero-unapproved-order checks `31/31` tests ke saath verified hain. Learning check aur Git commit pending. [Learning log](LEARNING_LOG.md#phase-7--guardrails--safety-input-tool-output-hitl--hard-limits)

**Topics (0/6)**
- [ ] Input guardrails
- [ ] Prompt injection protection
- [ ] Output guardrails
- [ ] Tool authorization and validation
- [ ] Human-in-the-loop
- [ ] Iteration and token limits

**Tasks**
- [x] Input guard: jailbreak detection, PII protection (email, phone, API keys, PAN, Aadhaar, Luhn-valid cards), scope validation with shopping-context false-positive protection
- [x] Prompt injection checks (user input + tool/RAG content dono — `sanitize_untrusted_text` & `validate_tool_result`)
- [x] Tool guard: authorization, write-tool block, schema validation, argument safety + user constraint preservation, action/token limits (`ExecutionBudget`)
- [x] HITL: sensitive actions (create/cancel order) par pending approval -> Astro Approve/Reject UI -> resume; bound to exact `(thread_id, action, target_id)` and session ownership, expiry returns 409 with zero unapproved orders
- [x] Output guard: data leakage (PII, API keys, system prompt, tracebacks), injection echo, unverified order confirmation claims, length caps
- [x] Hard limits: max iterations (`MAX_TOOL_CALLS`, `MAX_ITERATIONS`), token budget (`MAX_AGENT_TOKENS`, `MAX_GRAPH_TOKENS`)
- [x] Adversarial test set (`backend/test_guardrails.py`: injection, jailbreak, PII, out-of-scope + benign false-positive checks)

**Files:** `backend/guardrails/input_guard.py`, `backend/guardrails/output_guard.py`, `backend/guardrails/tool_guard.py`, `backend/test_guardrails.py`

**Exit criteria**
- Adversarial tests show expected allow/block behavior; measure false positives and misses, do not claim perfect protection
- Bina approval ke koi order create nahi hota
- Tests + commit

---

## Phase 8: LLMOps & Observability

**Goal:** Cost/latency control, caching, model routing aur deep tracing.

**Current progress:** `backend/cache/redis_cache.py` (scoped retrieval/price/response caching with revision-keyed invalidation, session isolation, and output-guard validation on cache hits), `backend/llm_gateway/` (Groq + OpenAI provider abstraction, fast/capable model routing, exponential backoff retry + fallback chain, token/cost estimation), aur `backend/observability/` (allowlisted distributed Langfuse spans + thread-safe `MetricsCollector` + `GET /metrics`) implement aur `36/36` tests ke saath verified hain. Learning check aur Git commit pending. [Learning log](LEARNING_LOG.md#phase-8--llmops--observability-redis-cache-llm-gateway--metrics)

**Topics (0/10)**

*8A: LLMOps*
- [ ] Redis caching
- [ ] Cache invalidation
- [ ] LLM Gateway
- [ ] Model routing
- [ ] Model fallback
- [ ] Retry and timeout policies

*8B: Observability*
- [ ] Distributed tracing
- [ ] Agent and tool traces
- [ ] Cost and token monitoring
- [ ] Latency and error monitoring

**Tasks**
- [x] Redis cache: eligible query cache + retrieval cache, TTL, session isolation; cache hits pass output guardrails; writes, live-price/market queries and sensitive responses bypass cache
- [x] Redis price cache: exact listing + market flag key, TTL, observed timestamp, source URL, hit rate and `provider_calls_avoided` metrics
- [x] Invalidation strategy (revision-keyed retrieval/response keys + `invalidate_prefix` + short TTL for prices)
- [x] LLM Gateway: provider abstraction (Groq + OpenAI) with token usage and estimated USD cost
- [x] Model routing: fast/low-cost LLM (`GROQ_FAST_MODEL`) vs capable LLM (`GROQ_AGENT_MODEL`)
- [x] Fallback chain, bounded retries with exponential backoff, and timeouts (`RetryPolicy`, `invoke_with_fallback`)
- [x] End-to-end trace: allowlisted metadata (`filter_metadata`, `trace_span`) across request, cache, gateway, agent, tools, guardrails
- [x] Token, cost, latency, error and cache metrics per request (`METRICS`, `GET /metrics`)

**Files:** `backend/cache/redis_cache.py`, `backend/llm_gateway/model_router.py`, `backend/llm_gateway/fallback.py`, `backend/llm_gateway/providers.py`, `backend/observability/tracing.py`, `backend/observability/metrics.py`, `backend/test_llmops.py`

**Exit criteria**
- Primary model fail karne par fallback chalta hai
- Cache hit/miss aur cost per request dashboard mein visible
- Cached result bhi output guardrails se pass hota hai + commit

---

## Phase 9: Evaluations

**Goal:** Online aur offline evaluation se system quality measurable banana.

**Current progress:** Online evaluator (`evals/online_evaluator.py`, wired before output guardrails & SSE in `app.py` with allowlisted Langfuse `eval_*` metadata and zero retry on completed writes), LLM-as-a-Judge (`evals/judge.py`), RAGAS-style offline metrics (`evals/rag_evaluator.py`: Faithfulness `1.0`, Answer Relevance `1.0`, Context Precision `0.9216`, Context Recall `1.0`), Agent trajectory evaluator (`evals/agent_evaluator.py` + `evals/agent_dataset.json`: 16 scenarios, `1.0` routing/constraint/tool-guard accuracy), aur CI regression runner (`evals/regression.py` + `evals/baseline.json`) implement aur `40/40` backend tests ke saath verified hain. Learning check aur Git commit pending.

**Topics (0/5)**
- [ ] RAGAS metrics
- [ ] LLM-as-a-Judge
- [ ] Agent trajectory evaluation
- [ ] Online evaluation
- [ ] Regression testing

**Tasks**
- [x] Online evaluator: groundedness, relevance, task completion, tool verification (`evals/online_evaluator.py`)
- [x] Generate draft -> evaluate -> output guardrails -> stream validated response; fail -> bounded safe partial fallback; never repeat completed writes due to a judge failure (`backend/app.py`)
- [x] RAGAS: faithfulness, answer relevance, context precision/recall (`evals/rag_evaluator.py`)
- [x] LLM-as-a-Judge with deterministic floor/cap (`evals/judge.py`)
- [x] Agent trajectory eval: sahi agent/tool choose hua ya nahi, constraint & safety compliance (`evals/agent_evaluator.py`, `evals/agent_dataset.json`)
- [x] Regression suite CI-ready script (`evals/regression.py`, `evals/baseline.json`)

**Files:** `evals/online_evaluator.py`, `evals/rag_evaluator.py`, `evals/agent_evaluator.py`, `evals/golden_dataset.json`

**Exit criteria**
- Baseline scores documented
- Regression script run karke score drop detect hota hai + commit

> Online eval current response evaluate karta hai. Offline eval poore system ki quality measure karta hai. Observability batati hai ki internally kya hua aur failure kahan aaya.

---

## Phase 10: Production: Docker, CI/CD, Deployment

**Goal:** Poore system ko containerize karke deploy karna.

**Current progress:** Backend & frontend Dockerfiles (`Dockerfile`, `frontend-astro/Dockerfile`, `compose.yaml`), complete `.env.example`, hardened `.gitignore`, GitHub Actions CI (`.github/workflows/ci.yml`), aur interview-ready `README.md` complete aur GitHub `main` par push ho chuke hain (`85d3976`, V2 archived on `v2-archive` & `v2.0`). Cloud deployment (backend host + Vercel frontend) aur hosted HTTPS/CORS/cookie verification next session ke liye pending hain.

**Topics (0/3)**
- [ ] Docker
- [ ] CI/CD
- [ ] Cloud deployment

**Tasks**
- [x] Backend `Dockerfile` (includes `backend/` + `evals/`), `frontend-astro/Dockerfile`, `compose.yaml` (backend, PostgreSQL, Redis, frontend)
- [x] `.env.example` complete & `.gitignore` hardened (zero secrets pushed)
- [x] GitHub Actions (`.github/workflows/ci.yml`): 40 backend tests, Phase 9 regression evals, Astro build, Docker build check
- [ ] Backend cloud hosting, frontend Vercel par
- [ ] Production env secrets, explicit CORS, cookie settings (HttpOnly, Secure, appropriate SameSite), CSRF protection and real hosting integration test
- [x] README: architecture diagram, setup steps, eval results, deployment notes (demo GIF/video optional)

**Exit criteria**
- Live URL par full flow chalta hai
- CI green
- README interview-ready

---

## Progress Tracker

| Phase | Done / Total |
| --- | --- |
| 1. Foundation, Sessions, Streaming & Tracing Base | 0 / 4 |
| 2. Advanced RAG I | 0 / 4 |
| 3. Advanced RAG II | 0 / 5 |
| 4. Agentic AI Core | 0 / 3 |
| 5. MCP Layer | 0 / 6 |
| 6. Autonomous Orchestration | 0 / 6 |
| 7. Guardrails & Safety | 0 / 6 |
| 8. LLMOps & Observability | 0 / 10 |
| 9. Evaluations | 0 / 5 |
| 10. Production | 0 / 3 |
| **Total** | **0 / 52 (0%)** |

---

**Architecture frozen. Ab ek concept samajhkar, implement karke, test karke aage badho.** 🚀

**First coding-agent request:** Read this entire roadmap. Start with Phase 1, topic 1 (anonymous sessions). Inspect the existing code, explain the current problem, compare practical alternatives, justify the chosen design, and show the before/after flow. Do not implement the entire phase or skip the teaching steps.
