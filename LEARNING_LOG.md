# V3 Learning Log

Har phase ke changes yahin simple Hinglish mein record karenge. Har entry mein **pehle ka flow → problem → alternatives → chosen fix aur kyun → code walkthrough → actual test result → remaining work** likhenge. Implementation aur verification ke baad user ka learning check bhi record hoga.

## Phase 1 · Topic 1 · Anonymous sessions

**Status:** First local exercise implemented and tested. Persistent session storage, thread ownership aur browser integration pending hain.

### Pehle kya tha aur problem kya thi?

V2 mein browser `session_id` bhejta hai aur backend directly us ID se state load karta hai. Session read route bhi path se ID leta hai. Code review mein separate browser ownership check nahi dikha. Example mein agar Browser B ko Browser A ka session ID mil jaaye, server ke paas caller ko identify karne ke liye separate credential nahi hai. Ye code review ka finding hai. Running V2 par test nahi chalaya. [V2 chat route](../flipkart-rag-v2/backend/app_v2.py#L183) · [V2 session route](../flipkart-rag-v2/backend/app_v2.py#L230)

### Options aur decision

| Option | Trade-off |
| --- | --- |
| Browser-generated ID request mein bhejna | Implement karna simple hai. Usi public ID se session load karoge toh ID aur access credential ek hi cheez ban jaate hain. |
| Server-generated secret in an HttpOnly cookie | Browser cookie automatically bhejta hai. Server secret validate karta hai, aur frontend JavaScript directly cookie nahi padh sakta. Multi-worker aur restart support ke liye shared storage chahiye. |

Second option choose kiya. First exercise ke liye Python dictionary use ki. Isse session issue aur verification ko external API ya database ke bina check kar sakte hain. PostgreSQL thread/history work ke saath durable storage dega.

### Fix aur code flow

```text
POST /session → valid cookie hai? → existing session return
                              no → random secret + session ID create
                                 → secret in HttpOnly cookie, ID in response
GET /session  → browser cookie → server lookup → own session or 401
```

- [backend/app.py](backend/app.py) mein `token_urlsafe(32)` secret banata hai. `uuid4()` separate session ID banata hai. Server dictionary secret ko ID se map karti hai. HTTPS par cookie ko `Secure` flag milta hai. Local HTTP exercise ke liye cookie HTTP par bhi kaam karti hai. Hosted HTTPS/proxy behavior alag verify karna hai. [FastAPI cookie docs](https://fastapi.tiangolo.com/advanced/response-cookies/)
- [backend/test_sessions.py](backend/test_sessions.py) do independent cookie jars use karta hai. Pehla browser same session reuse karta hai. Doosra browser public ID query mein ya cookie mein dekar bhi pehla session read nahi kar pata. First browser cookie delete karne par access 401 ho jaata hai.

### Actual verification

`v3/` se chalaya:

```powershell
..\.venv\Scripts\python.exe -B -m unittest backend.test_sessions -v
```

**Result:** 1 test passed. No external API credentials required. Session state app process restart par reset hoti hai. Actual browser, production CORS/CSRF, PostgreSQL, thread ownership, SSE aur Langfuse abhi verify nahi hue.

### Learning check

1. Session ID aur secret cookie ka role alag kyun hai?
2. Browser A cookie delete kare toh server usko kaise identify karega?
3. Mini exercise: predict karo ki doosre browser mein `GET /session` pehle aur `POST /session` ke baad kya return karega. Phir test mein apni prediction check karo.

## Phase 1 · Persistent sessions, history, SSE and tracing

| Problem | Alternatives aur chosen fix |
| --- | --- |
| In-memory sessions app restart mein vanish ho jaati thi | SQLite local test ke liye easy hai. Phase 1 runtime PostgreSQL use karta hai taaki API restart ke baad session aur chats reopen ho sakein. SQLAlchemy Core table/transaction primitives use kiye, custom ORM wrappers ki zaroorat nahi thi. |
| Thread ID milne se data expose ho sakta tha | Har thread read, write aur delete mein session owner filter lagta hai. Cookie token ka hash DB mein jaata hai. Session 30 days mein expire hoti hai. Expired sessions next new-session creation par purge hoti hain. Thread delete par messages cascade se delete hote hain. |
| UI ko save progress aur final result chahiye | Plain JSON final result de sakta tha. FastAPI `ServerSentEvent` native SSE frames banata hai. `event` UI ko frame ka type batata hai aur `data` payload rakhta hai. Final event commit ke baad yield hota hai. PostgreSQL row lock same thread par concurrent writes serialize karta hai. |
| Cookies frontend aur backend ke beech travel karni hain | Browser cross-origin setup mein extra credentials/cookie behavior hota. Astro dev proxy same-origin URL deta hai. Backend explicit credentialed CORS aur write-origin check bhi lagata hai. Production HTTPS/proxy setup deployment par verify hoga. |
| Debug trace chahiye, private chat text export se bachana hai | Full automatic payload tracing ke bajaye Langfuse ka native `start_as_current_observation(as_type="span", name="v3.chat")` use kiya. Span ke andar sirf outcome allowlist se attach hota hai. Shutdown par `flush()` buffered spans export karta hai. [Langfuse instrumentation docs](https://langfuse.com/docs/observability/sdk/instrumentation) |

### Test results and limits

PostgreSQL 17 aur temporary SQLite par API suites pass hui. Cases mein session reuse, browser isolation, origin policy, persistence across app instances, deletion, progress → final ordering, five sample chat inputs aur trace metadata allowlist cover hue. Five-query smoke check transport/save verify karta hai. Product relevance later phases mein evaluate hogi.

Astro V2 ka shared layout aur styles V3 mein reuse hue. Astro build pass hua. Chrome mein message send hua, reply aaya aur reload ke baad message reopen hua. Doosre browser session mein chat list empty thi. Local run instructions [README.md](README.md) mein hain.

Local verification mein Docker ka Linux engine pehle stopped tha. Docker Desktop start karke PostgreSQL 17 locally run kiya, phir DB tests repeat kiye. Agent-browser global command PATH par nahi tha, isliye `npx agent-browser` se browser check run hua. Copied frontend dependency lockfile par npm ne 11 advisories report kiye. Dependency remediation is phase check mein nahi ki.

Langfuse dashboard check ke liye project keys chahiye. Hosted HTTPS/CORS aur final learning check bhi pending hain. V3 workspace ke liye Git checkout available nahi mila, isliye commit pending hai.

### Learning check

1. Thread UUID pata hona aur thread access hona alag kaise hai?
2. SSE ka `final` event database commit ke baad kyun aata hai?
3. Mini exercise: same browser mein chat bhejo, backend restart karo aur reload karke dekho ki chat kaise reopen hoti hai.

### Resume checkpoint · 2 Dec 2026

- **Yahan tak verified:** Local PostgreSQL sessions and chat history, thread ownership, SSE, five-query smoke test, Astro build aur Chrome mein send/reopen + separate browser isolation.
- **Kal ka pehla step:** Langfuse project credentials milne par ek test chat bhejo. Dashboard mein `v3.request` aur `v3.chat` dekho aur verify karo ki raw message, cookie aur IDs trace metadata mein nahi hain.
- **Sign-off baaki:** Hosted HTTPS/same-origin proxy check, learning check aur Git commit. Last check mein V3 ka Git checkout available nahi mila. Frontend dependency advisories bhi open hain.
- **Learning recap:** SSE ka `final` event database commit ke baad aata hai. Isse UI chat ko saved tabhi dikhati hai jab reload par woh database se wapas aa sake.

## Phase 2 · Local hybrid retrieval

V2 mobile CSV se 20 distinct model/RAM/storage variants ka local catalog build hua. FastAPI mein `GET /products/search` existing session cookie ke saath ranked list deta hai. Ek hi catalog revision se MiniLM vector search aur BM25 search chalti hain. RRF dono rankings merge karta hai, phir cross-encoder shortlist reorder karta hai. Brand aur storage filters dono search paths par apply hote hain.

Real models se `Samsung phone with a large battery` par top three compare kiye.

| Search | Top three in order |
| --- | --- |
| Dense only | Galaxy F13 64 GB, Galaxy F23 5G 128 GB, Galaxy F22 64 GB |
| Hybrid | Galaxy F13 64 GB, Galaxy F22 64 GB, Galaxy F23 5G 128 GB |
| Hybrid + reranker | Galaxy F23 5G 128 GB, Galaxy F22 64 GB, Galaxy F13 64 GB |

Is sample mein reranker ne ordering badli. Result quality judge karne ke liye expected matches aur aur queries chahiye. FastAPI smoke check mein session ke bina 401 mila aur session create karne ke baad brand-filtered shortlist mili. Five unit tests pass hue, including revision switching, failed publish fallback, strict quote filtering aur Phase 1 chat/session regressions.

Chat UI bhi wahi search use karti hai. Local browser test mein battery query se teen phone variants aaye aur reload ke baad wahi shortlist reopen hui. Is check mein SQLite use ki. Astro build aur five backend tests pass hue.

Serper se 20 initial candidate URLs mile. Flipkart Search aur Extract lookup ke baad 14/20 exact listing prices resolve hue. Unmein se ek listing ka actual storage candidate se different tha. Revised pilot mein 13 initial variants retain hue aur 7 replacements add hue. Revised set ke 20/20 exact product IDs, RAM, storage aur quoted prices verify hue. Har record ke saath independent RAM/storage source hai. Fresh ₹20,000 budget test mein under-budget listing include hui aur over-budget listing exclude hui. [Initial pilot](flipkart-pilot-results.json) · [Revised pilot](flipkart-verified-pilot.json)

AstraDB active hai. MCP ke `GetCollections` tool ne `flipkart_v3_phones` list kiya. Revised catalog ke 20 vectors dedicated 384-dimensional cosine collection mein publish aur read-back verify hue. Dense-only, hybrid aur reranked modes ne exact Samsung Galaxy A55 256 GB variant retrieve kiya. Browser preview ab yahi AstraDB catalog use karti hai.

Search API mein rating filter aur historical catalog price add hue. AstraDB publisher revision activate karne se pehle read-back karke sabhi product IDs verify karta hai. Incomplete cloud revision par previous catalog active rehne ka unit test pass hua. Pilot refresh ke liye 20 product API calls lagti hain aur budget query par maximum five quote calls lagti hain. Catalog mein factual fields aur source URLs retain kiye. Scale-up aur public reuse review is pilot ke scope se bahar hain. Langfuse dashboard sign-off aur Git commit deferred hain. [Run instructions](README.md#phase-2-phone-retrieval)

### Resume checkpoint · 3 Dec 2026

- **Done:** Phase 2 ka 20-variant pilot complete hai. Revised catalog mein 13 initial listings aur 7 verified replacements hain. Exact product IDs, RAM, storage, observed prices aur independent specs sources [pilot results](flipkart-verified-pilot.json) mein hain.
- **Verified:** AstraDB MCP ne collection list ki, 20 vectors publish aur read-back verify hue, aur AstraDB-backed chat ne Samsung Galaxy A55 256 GB retrieve kiya. Reply page reload ke baad bhi mila. Live budget API ne ₹20,000 limit par ₹16,999 ka fresh quote return kiya. Five backend tests pass hue.
- **Local preview:** `http://127.0.0.1:4321/` par chat AstraDB catalog use karti hai. Same preview restart karne ke liye frontend ko `--host 127.0.0.1 --port 4321` par chalao. Backend ke liye `BROWSER_ORIGIN=http://127.0.0.1:4321`, `DATABASE_URL=sqlite:///phase2-preview.sqlite3` aur `--env-file .env --port 8001` use karo. Existing `catalog.json` active AstraDB revision point karti hai. [Run instructions](README.md)
- **Kal ka pehla step:** Phase 2 ka practical walkthrough karo. Ek query ko ingestion se dense search, BM25, RRF aur reranking tak trace karo. Phir Phase 3 ka first topic, query understanding, roadmap se review karo.
- **Later:** Greeting handling, irrelevant-result rejection, Langfuse dashboard sign-off aur Git commit deferred hain. Strict storage aur live budget filters abhi search API par hain. Chat free-text se in filters ko extract nahi karti.

## Phase 4 · Sales Agent ke liye product search tool

Pehle search aur live-budget logic HTTP handler mein combine hota tha. Sales Agent ko wahi behavior dene ke liye handler ko internally call kar sakte the ya shared Python function use kar sakte the. Shared function choose kiya taaki extra HTTP call ke bina API aur agent dono ek hi logic use kar sakein.

`backend/tools/product_tools.py` mein `ProductSearchInput` query aur filters validate karta hai. `search_products` existing retrieval call karta hai. Budget diya ho toh maximum five shortlisted listings ke fresh quotes check hote hain aur sirf verified in-budget results return hote hain.

Retrieval aur session suites ke 5 tests pass hue. Mocked provider test mein exact-budget quote include hua, over-budget aur unavailable quotes exclude hue, aur quote status `partial` aaya. Sales Agent aur `/chat` integration agla step hai. Learning check pending hai.

## Phase 4 · Specialist routing, tool calls and chat integration

Pehle `/chat` latest message ko seedha catalog search mein bhejta tha. Ab explicit order intent Booking ko, specs/comparison Technical ko, aur discovery/pricing Sales ko route hoti hai. Simple rules choose kiye kyunki in common intents ke liye extra model call ki zaroorat nahi hai.

Configured Groq model tool choose karta hai aur arguments bhejta hai. Python specialist allowlist aur Pydantic schema check karta hai, phir tool result model ko return karta hai. Maximum two tool calls allowed hain. User-facing product facts catalog aur quote result se render hote hain. Booking selection read-only hai. Existing chat history flow database commit ke baad SSE final reply bhejta hai.

11 backend tests aur Astro build pass hue. Tests mein Sales tool ne 128 GB aur ₹20,000 constraints forward kiye, Technical ne do named models compare kiye, Booking write reject hua, malformed args aur tool failure recover hue, aur SSE reply history mein reopen hua. Trace names test recorder mein verify hue.

Live smoke test mein V2 ka existing Groq key temporary process settings mein use hua. V3 ke AstraDB catalog aur temporary SQLite ke saath Sales ne Galaxy A55 256 GB retrieve kiya, Technical ne A55 aur A35 compare kiye, aur Booking ne order writes unavailable batakar selection options dikhaye. Teenon final replies history mein verify hue. Separate live SerpApi request mein exact listing price, offers, bank offers, EMI aur stock fields aaye. V3 credentials copy nahi kiye gaye. Langfuse dashboard, Git commit aur learning sign-off pending hain.

### Resume checkpoint · 10 Dec 2026

- **Done:** Phase 4 implementation aur functional verification complete hai. Teen specialist routes, local tool validation, bounded tool calls aur SSE history verify hue.
- **Next session:** Phase 4 ka ek request walkthrough karo. `backend/app.py` se `orchestration/router.py`, `agents/shopping.py`, `tools/tool_registry.py` aur `tools/product_tools.py` tak query trace karo, phir dekho reply save aur stream kaise hoti hai.
- **Sign-off pending:** Live Langfuse dashboard check, Git commit aur learning check. V3 agent mode ke liye `GROQ_API_KEY` config chahiye.
- **Phase 5 se pehle planned:** V3 ke 20 mobile variants ke baad V2 se small laptop pilot import aur category-filtered retrieval verify karna hai. TVs, smartwatches, refrigerators aur washing machines subsequent batches mein planned hain. Live quote coverage category-wise check hogi.

## Phase 3 · Corrective RAG, context builder and retrieval evals

### Pehle kya tha aur problem kya thi?

Pehle `backend/query.py` mein basic follow-up resolution, constraint parsing aur single-step rewrite tha, lekin teen gaps the:
1. Multi-product comparison queries (`Compare Samsung Galaxy A55 vs POCO X7`) single query mein decompose nahi hoti thi.
2. Retrieval quality ka structured score (`retrieval_confidence`, `confidence_score`, `retried`, `external_lookup_recommended`) aur deterministic constraint compliance check alag se nahi tha.
3. Context engineering (dedup, token budget, numbered `[1]` citations, untrusted-text sanitization) aur golden dataset + Recall@K/MRR baseline script missing the. Saath hi `backend/test_sessions.py` mein `corrective_search` ke baad `v3.retrieval.evaluate` span aur `product_tools.search` patch gap ki wajah se 1 regression fail ho raha tha.

### Alternatives aur chosen approach

- **LLM-based query rewriting vs deterministic rule-based rewriting/decomposition:** LLM rewriter flexible hai par har search par extra latency aur token cost add karta hai aur kabhi-kabhi hard constraints silently drop kar deta hai. Deterministic `rewrite_query` + `decompose_query` zero-cost, fast, aur predictable hai; hard constraints (`brand`, `storage_gb`, `category`, `min_rating`) kabhi relax nahi hote.
- **Unbounded vs bounded corrective retry:** Bounded loop (`max_retries=2`: pehle noise-stripped rewrite, phir comparison decomposition) infinite loop aur latency spike prevent karta hai. Insufficient evidence par `external_lookup_recommended=True` flag milta hai.
- **Raw product dump vs budgeted context builder:** [backend/context_builder.py](backend/context_builder.py) duplicate IDs/variants hatata hai, `max_tokens` budget enforce karta hai, `[n]` citations actual `source` URL se bind karta hai, aur prompt-injection-like phrases sanitize karta hai.

### Actual verification & baseline metrics

Command:
```powershell
..\.venv\Scripts\python.exe -B -m unittest discover -s backend -v
..\.venv\Scripts\python.exe -B -m evals.rag_evaluator --compare-raw
```

- **Unit tests:** `16 / 16` passed (including 5 new Phase 3 tests in [backend/test_phase3.py](backend/test_phase3.py) aur fixed [backend/test_sessions.py](backend/test_sessions.py)).
- **Golden dataset baseline** ([evals/golden_dataset.json](evals/golden_dataset.json) — 38 queries: 34 positive + 4 out-of-catalog negatives, seed catalog lexical mode):

| Metric | Raw Search | Corrective RAG |
| --- | --- | --- |
| Recall@1 | 1.0 | 1.0 |
| Recall@3 | 1.0 | 1.0 |
| Recall@5 | 1.0 | 1.0 |
| MRR | 1.0 | 1.0 |
| Negative Rejection Rate (4 out-of-catalog) | 0.50 (2/4) | **1.00 (4/4)** |
| Retry Trigger Count | 0 | 4 |

- **Remaining limits:** Seed catalog 31 variants (20 phones + 11 laptops) ka hai aur lexical fallback par evaluate hua; larger AstraDB/dense catalog par baseline dubara run karna chahiye. Catalog-miss par automatic live API discovery + publish abhi pending hai (sirf `external_lookup_recommended` flag return hota hai).

### Learning check

1. Corrective RAG mein hard constraints (brand, storage, budget) ko retry ke dauraan relax kyun nahi karte?
2. Raw search aur Corrective RAG dono ka Recall@5 `1.0` tha, phir bhi Negative Rejection Rate `0.5` se `1.0` hona kyun matter karta hai?
3. Mini exercise: [evals/golden_dataset.json](evals/golden_dataset.json) mein ek naya out-of-catalog ya noisy query add karo aur `python -m evals.rag_evaluator --compare-raw` chala kar dekho retry trigger hota hai ya nahi.

### Resume checkpoint · 22 Dec 2026

- **Done:** Phase 3 core implementation & verification complete (`backend/query.py` rewriting/decomposition/evaluation/bounded corrective retry, `backend/context_builder.py` dedup/token budget/citations/sanitization, `evals/golden_dataset.json` 38 queries, `evals/rag_evaluator.py`, `backend/test_phase3.py`, plus `test_sessions.py` regression fix). `16/16` backend unit tests passing.
- **Measured baseline:** Recall@1/3/5 = `1.0`, MRR = `1.0`, Negative Rejection Rate improved from `0.50` (raw) to `1.00` (Corrective RAG), 4 retries triggered.
- **Next session (deferred by user):** Multi-category catalog expansion for **TV, Smartwatch, Refrigerator, Washing Machine** from `flipkart-rag-v2/backend/data/` CSVs (Option C Hybrid: offline CSV seeds for RAG/evals now + optional selective SerpApi verification later). Requires making `ram_gb` and `storage_gb` optional (`int | None = None`) in `backend/retrieval.py` (`Product`), updating rendering/context builder and `BRANDS`, and adding multi-category queries to `evals/golden_dataset.json`.
- **Still pending overall:** Catalog-miss auto live-discovery publish hook, Langfuse dashboard check, Git init/commit, and topic learning-check sign-offs.

## Phase 5 · MCP Layer (Product, Market, Order MCP + Client + Idempotency)

### Pehle kya tha aur bugs kya nikle?

[backend/mcp_server.py](backend/mcp_server.py) (`FastMCP` se `product`, `market`, `order` servers) aur [backend/tools/mcp_client.py](backend/tools/mcp_client.py) (`stdio_client` + `ClientSession`) ka skeleton already present tha, aur `MCP_ENABLED=true` par [backend/agents/shopping.py](backend/agents/shopping.py), [backend/app.py](backend/app.py), aur [backend/orchestration/graph.py](backend/orchestration/graph.py) usko call karte the. Lekin zero MCP tests the.

Real `stdio` run par **do real bugs** pakde gaye:
1. **JSON `TextContent` fallback missing:** `mcp==1.30.0` mein `FastMCP` jab `-> dict` return karta hai, toh payload `result.content[0].text` (JSON string) mein aata hai aur `result.structuredContent` `None` rehta hai. Pehle `mcp_client.py` sirf `structuredContent` check karta tha, isliye har real tool call `ValueError("MCP tool returned no structured result")` par fail ho raha tha.
2. **`anyio` `ExceptionGroup` leak:** `async with stdio_client(...)` aur `ClientSession(...)` ke andar `raise ValueError("MCP tool unavailable")` karne par `anyio` TaskGroup usko nested `ExceptionGroup` mein wrap kar deta tha, jisse `app.py` ka `except ValueError:` usko catch nahi kar pata.
3. **Working directory (`cwd`):** `StdioServerParameters` mein `cwd` pin nahi tha, isliye `v3/` ke bahar se call karne par `python -m backend.mcp_server` import fail ho sakta tha.

### Alternatives aur chosen fix

- **Installed `mcp` SDK (`FastMCP` + `ClientSession`) vs `langchain-mcp-adapters`:** `mcp==1.30.0` already installed hai aur `langchain` installed nahi hai (`shopping.py` direct `httpx` use karta hai). Native `mcp` client rakhna zero extra dependencies aur minimal boilerplate deta hai.
- **Fix in [backend/tools/mcp_client.py](backend/tools/mcp_client.py):**
  - `_server_params(kind)` mein `cwd=str(V3_ROOT)` pin kiya.
  - `_extract_payload(result)` pehle `structuredContent` dekhta hai, phir JSON `TextContent` parse karta hai.
  - `call_tool()` mein `ValueError` ko `async with` blocks ke **bahar** raise kiya taaki `ExceptionGroup` leak na ho.
  - `discover_tools(kind)` helper add kiya taaki tool discovery cleanly call aur test ho sake.
- **Order write safety:** `order` MCP server intentionally sirf read-only tools (`get_order_status`, `get_approval`) expose karta hai; `create`/`cancel` writes HITL approval (`POST /threads/{thread_id}/approvals/{approval_id}`) + transactional idempotency (`orders.c.id == approval_id`, `WHERE state='pending'`) se guarded hain.

### Actual verification

Command:
```powershell
..\.venv\Scripts\python.exe -B -m unittest discover -s backend -v
```

- **Result:** `21 / 21` tests passed (10.76s), including 5 new Phase 5 tests in [backend/test_mcp.py](backend/test_mcp.py):
  - Tool discovery on all 3 MCP servers (`product`, `market`, `order`) + no unapproved write tools on `order`
  - Real `stdio` invocation of `search_products`, `get_specs`, `compare_products`, and unknown-tool rejection
  - `market` MCP returns `provider_unavailable` / `quote=None` / `stock=None` when `SERPAPI_API_KEY` is absent
  - `run_agent(..., Settings(mcp_enabled=True))` routes tool calls through `mcp_client.invoke`
  - Order approval idempotency (repeat buy doesn't duplicate pending approvals; repeat approve creates only 1 `mock_orders` row; post-approval reject returns `409`; other browser session gets `404`)

### Learning check (kal ke liye ready)

1. Local Python function call vs MCP `stdio` server call mein main architecture difference kya hai, aur `list_tools()` discovery kyun zaroori hai?
2. `order` MCP server par `create_order` / `cancel_order` expose kyun nahi kiye gaye?
3. Repeat `POST /threads/{thread_id}/approvals/{approval_id}` call par duplicate order kaise rukta hai?

### Resume checkpoint · 23 Dec 2026

- **Done:** Phase 5 MCP client fixes ([backend/tools/mcp_client.py](backend/tools/mcp_client.py)) + 5 end-to-end tests ([backend/test_mcp.py](backend/test_mcp.py)). `21 / 21` backend tests passing.
- **Kal ka pehla step:** Phase 5 ka 5-min walkthrough + upar diye 3 learning-check questions discuss karna, phir Phase 6 (Autonomous Orchestration) verify/extend karna.
- **Note:** `MCP_ENABLED` `.env` mein default `false` hai (local fast path); `MCP_ENABLED=true` set karke live app mein MCP mode test kar sakte hain. Har tool call abhi fresh stdio subprocess spawn karta hai (`shortcut` — scale/latency par persistent session ya streamable-HTTP transport use karna hoga).

## Phase 6 · Autonomous Orchestration (LangGraph Planner, Supervisor, Replan & Checkpointing)

### Pehle kya tha aur gaps kya the?

[backend/orchestration/graph.py](backend/orchestration/graph.py) mein basic `StateGraph(Plan)` (`plan → supervise → evaluate → replan → finish`) aur `app.py` mein `PostgresSaver` hook pehle se tha, par 3 gaps the:
1. `needs_plan()` sirf `"compare X vs Y"` queries pakadta tha — multi-step objectives jaise `"best gaming laptop under 80000, compare specs, verify price"` graph mein jaate hi nahi the.
2. `replan()` failure par exact same `live_price` call blind retry karta tha (agar live-price API down ho toh dubara fail hota), aur `Plan` state mein `completed_tasks`, `errors`, `iterations`, `replanned` track nahi hote the.
3. Checkpoint `thread_id` mein `session_id` prefix nahi tha, aur Phase 6 ke liye koi unit test nahi tha.

### Chosen fix

- [backend/orchestration/graph.py](backend/orchestration/graph.py):
  - `MULTI_STEP` detection add ki taaki multi-step discovery + specs/price objectives `StateGraph` mein route hon (aur Booking agent bina explicit buy/cancel intent ke kabhi trigger na ho).
  - `Plan` state mein `completed_tasks`, `errors`, `iterations`, `replanned`, `budget`, `exhausted` add kiye (`MAX_ITERATIONS = 2` bounded autonomy).
  - `replan()` mein **reflection fallback** add kiya: live-price/budget call fail hone par `catalog_only=True` se catalog specs retrieve karta hai aur `quote_status="provider_unavailable"` + `"I could only verify part of the request."` mark karta hai (kabhi false in-budget claim nahi karta).
- [backend/app.py](backend/app.py): checkpoint `thread_id` ko `f"{session_id}:{body.thread_id}:{uuid4()}"` se session-scope kiya.
- [backend/test_orchestration.py](backend/test_orchestration.py): 5 focused tests add kiye (multi-step gaming laptop objective, `threading.Barrier` se real parallel execution proof, failure injection -> replan fallback, persistent failure -> bounded partial response, aur `MemorySaver` checkpointer persistence/recovery).

### Actual verification

Command:
```powershell
..\.venv\Scripts\python.exe -B -m unittest discover -s backend -v
```

- **Result:** `26 / 26` tests passed (all Phase 1–6 suites).

### Learning check (kal ke liye ready)

1. `StateGraph` mein `evaluate → replan → evaluate` loop ko infinite loop banne se kaunse 3 guards rokte hain?
2. Live-price API timeout hone par `replan()` catalog-only specs kyun dikhata hai, aur phir bhi `"I could only verify part of the request."` kyun lagata hai?
3. LangGraph checkpointer mein `thread_id` ko `session_id` se scope karna security ke liye kyun zaroori hai?

### Resume checkpoint · 23 Dec 2026 (Phase 5 + 6 Done)

- **Done:** Phase 5 (MCP Layer) aur Phase 6 (Autonomous Orchestration) dono ka implementation + tests complete (`26 / 26` tests pass).
- **Kal ka pehla step:** Phase 5 aur Phase 6 ka short walkthrough + learning check questions discuss karna, phir **Phase 7 (Guardrails & Safety)** par aage badhna (`backend/guardrails.py` already skeleton ke roop mein exist karta hai).


## Phase 7 · Guardrails & Safety (Input, Tool, Output, HITL & Hard Limits)

### Pehle kya tha aur gaps kya the?

Pehle single-file `backend/guardrails.py` (30 lines) mein sirf basic `INJECTION` aur `PRIVATE` regex the, aur `agents/shopping.py` mein tool validation inline tha. Panch clear gaps the:
1. **Input layer:** Jailbreak patterns (`DAN`, `developer mode`), payment cards (Luhn), PAN/Aadhaar, aur out-of-scope requests (poems, medical/legal advice, coding homework) block nahi hote the.
2. **Indirect prompt injection:** `context_builder.py` catalog text sanitize karta tha, par `agents/shopping.py` aur `orchestration/graph.py` ke tool outputs bina sanitize kiye LLM messages aur final render mein jaate the.
3. **Tool layer:** Write-tool block, tool-argument safety check, aur explicit token budget ek dedicated `tool_guard` mein nahi the.
4. **Output layer:** System prompt fragments, internal tracebacks/file paths, aur fabricated `"Your order has been placed"` / `"Payment successful"` claims check nahi hote the.
5. **Adversarial & HITL tests:** Injection/jailbreak/out-of-scope false-positive measurement aur expired-approval safety ke dedicated tests missing the.

### Alternatives aur chosen fix

- **LLM-based guardrail classifier vs deterministic Pydantic + regex/Luhn guards:** Har request par extra LLM classifier call latency aur cost badhata hai aur khud prompt-injection target ban sakta hai. Deterministic rules fast, zero-cost, aur predictable hain; trade-off ye hai ki novel paraphrased attacks miss ho sakte hain (no perfect protection claim).
- **Modular `backend/guardrails/` package:**
  - [backend/guardrails/input_guard.py](backend/guardrails/input_guard.py): `check_input()` (`InputGuardResult`), `redact_pii()` (email, phone, API keys, bearer/session tokens, PAN, Aadhaar, Luhn-valid payment cards), `OUT_OF_SCOPE` with `SHOPPING_CONTEXT` false-positive protection, aur `sanitize_untrusted_text()` / `sanitize_tool_result()`.
  - [backend/guardrails/tool_guard.py](backend/guardrails/tool_guard.py): `WRITE_TOOLS` block (`write_requires_hitl_approval`), specialist allowlists, Pydantic schema + argument safety + user hard-constraint enforcement, `ExecutionBudget` (max iterations, max tool calls, max tokens), aur `validate_tool_result()`.
  - [backend/guardrails/output_guard.py](backend/guardrails/output_guard.py): `check_output()` (`OutputGuardResult`) blocking PII, system-prompt/env/traceback leaks, injection echoes, unverified order/payment claims, aur oversized/empty responses.
- **Wired across app:** [backend/app.py](backend/app.py) (`check_input`, `check_output`, `redact_pii` before DB insert, allowlisted `input_guard`/`output_guard` Langfuse metadata), [backend/agents/shopping.py](backend/agents/shopping.py) (`ExecutionBudget` + `validate_tool_call` + `validate_tool_result`), [backend/orchestration/graph.py](backend/orchestration/graph.py) (`validate_tool_result` + `max_tokens` guard), aur [backend/context_builder.py](backend/context_builder.py).

### Actual verification

Commands:
```powershell
..\.venv\Scripts\python.exe -B -m unittest discover -s backend -v
..\.venv\Scripts\python.exe -B -m evals.rag_evaluator --compare-raw
```

- **Unit & adversarial tests:** `31 / 31` passed (including 5 new Phase 7 tests in [backend/test_guardrails.py](backend/test_guardrails.py)):
  - Adversarial set: `13 / 13` attacks blocked (`injection`, `jailbreak`, `pii`, `out_of_scope`), `0 / 6` benign shopping queries false-positived (including `"Best laptop for python coding under 60000"` aur `"Phone for a medical student"`).
  - Tool guard: write tools blocked, unauthorized tools blocked, injected tool args blocked, hard user constraints preserved, poisoned RAG/tool payloads neutralized (`[removed]`).
  - Output guard: empty/oversized, PII, system prompt, traceback, injection echo, and unverified order claims blocked.
  - Hard limits: `ExecutionBudget` stops `run_agent` before calling LLM when token budget is exceeded.
  - HITL safety: `buy <listing_id>` creates 0 orders until approved; expired approval returns `409` with 0 orders; PII message is redacted before DB save and traced with category only.
- **RAG evaluator regression:** Recall@1/3/5 = `1.0`, MRR = `1.0`, Negative Rejection Rate = `1.0` (unchanged).
- **Remaining limits:** Deterministic regex/Luhn guards novel obfuscated or multilingual jailbreaks miss kar sakte hain; production mein LLM-based or dedicated classifier (e.g. Llama Guard) layer add karna optional enhancement hai.

### Learning check (kal ke liye ready)

1. Payment card detection mein plain 16-digit regex ki jagah **Luhn checksum** kyun use kiya, aur `OUT_OF_SCOPE` ke saath `SHOPPING_CONTEXT` check kyun lagaya?
2. User input clean hone ke baad bhi tool/RAG output par `validate_tool_result()` (indirect prompt-injection sanitization) kyun zaroori hai?
3. Agar `ExecutionBudget` ya `output_guard` trigger hota hai, toh user ko kya dikhta hai aur raw sensitive data DB ya Langfuse mein jaane se kaise rukta hai?


## Phase 8 · LLMOps & Observability (Redis Cache, LLM Gateway & Metrics)

### Pehle kya tha aur gaps kya the?

Pehle [backend/cache.py](backend/cache/redis_cache.py) sirf 34-line `cache_get`/`cache_put` tha (sirf price quotes ke liye), aur [backend/agents/shopping.py](backend/agents/shopping.py) mein Groq → OpenAI fallback inline tha bina retry policy, model routing, token/cost tracking, ya retrieval/response caching ke.

### Alternatives aur chosen fix

- **Cache invalidation: global flush vs revision-keyed + prefix invalidation:** Global `FLUSHDB` unrelated entries aur multi-worker safety tod deta hai. Revision-keyed keys (`v3:retrieval:{revision}:...`, `v3:response:{session_hash}:{revision}:...`) naya catalog publish hote hi purani entries ko zero-cost bypass kar dete hain, aur `invalidate_prefix()` explicit purge support karta hai. Volatile live-price/market aur booking/write queries response cache ko bypass karti hain, aur har cached response bhi `check_output()` se pass hota hai.
- **LLM Gateway (`backend/llm_gateway/`):**
  - `model_router.py`: lightweight tasks (`classification`, `rewrite`, `booking`, simple `sales`) -> `fast` (`GROQ_FAST_MODEL`), complex/comparison/budget tasks -> `capable` (`GROQ_AGENT_MODEL`).
  - `fallback.py`: transient errors (`408/429/5xx`, timeout, transport) par bounded exponential backoff retries (`RetryPolicy`), non-retryable client errors (`400/401/403`) par immediate fallback to OpenAI (`https://api.openai.com/v1/`).
  - `providers.py`: token usage extraction (with char/4 fallback) + `estimate_cost_usd()`.
- **Observability (`backend/observability/`):**
  - `tracing.py`: `filter_metadata()` allowlist se raw prompts/cookies/API keys strip karta hai; `trace_span()` automatic `latency_ms` aur error metadata attach karta hai.
  - `metrics.py`: thread-safe `MetricsCollector` (`METRICS`) + `GET /metrics` (session-scoped) tracking cache hit rate, `provider_calls_avoided`, prompt/completion tokens, estimated USD cost, error counts, aur per-stage latency.

### Actual verification

Command:
```powershell
..\.venv\Scripts\python.exe -B -m unittest discover -s backend -v
```

- **Result:** `36 / 36` passed (including 5 new Phase 8 tests in [backend/test_llmops.py](backend/test_llmops.py)):
  - Model routing (`fast` vs `capable` tiers + provider chain)
  - Primary 503 failure → 2 backoff retries → automatic OpenAI fallback with token/cost/fallback metrics
  - Revision-keyed retrieval cache invalidation, session-isolated response cache, price cache `provider_calls_avoided`, prefix invalidation, and write/volatile cache bypass
  - End-to-end response cache hit + poisoned cached entry STILL blocked by `output_guard` + `GET /metrics` snapshot
  - `filter_metadata` + `trace_span` stripping sensitive keys (`cookie`, `raw_prompt`, `api_key`)

### Learning check (kal ke liye ready)

1. Retrieval aur response cache keys mein `catalog revision` include karne se cache invalidation kaise simplify hoti hai?
2. `invoke_with_fallback()` mein 503/429 par retry kyun karte hain, lekin 401/400 par retry kiye bina seedha fallback provider par kyun jaate hain?
3. Cached response ko return karne se pehle dubara `output_guard` se pass karna kyun zaroori hai?


## UI Upgrade · Animated Astro Shopping Concierge (Design Skills + Chrome E2E)

### Kya upgrade kiya gaya

Purane minimal Astro chat UI ko `design-spells`, `design-spatial`, `ui-a11y`, aur `ui-skills` principles apply karke upgrade kiya gaya (zero extra npm dependencies, zero `innerHTML`):
- [frontend-astro/src/layouts/Layout.astro](frontend-astro/src/layouts/Layout.astro): `Fraunces` + `Inter` + `JetBrains Mono` fonts, spin-animated SVG dark/light toggle.
- [frontend-astro/src/styles/global.css](frontend-astro/src/styles/global.css): GPU-accelerated animations (`rise-in`, `pop-in`, `float-slow`, `pulse-ring`, `typing-wave`, `shimmer-sweep`, `card-spell` spotlight), `overflow-x: clip`, aur `prefers-reduced-motion` support.
- [frontend-astro/src/pages/index.astro](frontend-astro/src/pages/index.astro): collapsible mobile drawer + desktop sidebar with thread delete, editorial welcome screen with 3 specialist starter cards, structured product cards (RAM/storage pills, verified `₹` badge, `https://` source link, one-click `Mock order`), SSE thinking wave pill, elevated HITL approval cards, aur live **Telemetry** drawer (`GET /api/metrics`).

### Actual verification (`astro build` + Chrome `agent-browser` E2E)

- **`npm run build`:** Passed cleanly in `319ms` (`dist/index.html`, zero errors).
- **Real Chrome E2E on `http://localhost:4321` (proxying FastAPI `:8001`):**
  - Desktop (`1280×800`) & Mobile (`390×844`) overflow gate: `scrollWidth - clientWidth = 0` (idle & after chat).
  - Starter card click triggered SSE `Searching…` stream; live Telemetry drawer populated `GET /api/metrics` (`reqCount`, `latency`).
  - Phase 7 PII guardrail blocked `"My email is test@example.com"` with `hasRawEmail: false` in DOM/history.
  - HITL flow (`buy MOBGYT2H76JPBMXB`) rendered pending approval card → Approve click resolved approval (`pendingAfterApprove: 0`) and created mock order.
  - Reload reopened full thread (`msgsAfterReload: 7`, `threads: 1`); **0 console/page errors**.

### Resume checkpoint · 23 Dec 2026 (Phases 1–8 + UI Done)

- **Done & verified:**
  - Backend Phases **1–8** complete: **`36 / 36` unit/integration tests passing**, RAG evaluator Recall@1/3/5 = `1.0` & Negative Rejection = `1.0`.
  - Upgraded animated Astro V3 UI built and Chrome E2E verified (`0` overflow, `0` errors).
- **Next session plan:**
  1. Quick walkthrough + learning check sign-off (Phases 5–8) so roadmap progress tracker update ho sake.
  2. **Phase 9 (Evaluations):** Online evaluator (`evals/online_evaluator.py`), RAGAS-style metrics, LLM-as-a-Judge, agent trajectory evaluator (`evals/agent_evaluator.py`), expanded golden dataset, aur CI regression script.
  3. **Phase 10 (Production):** Docker Compose hardening, GitHub Actions CI/CD, Vercel + backend deployment, Langfuse live dashboard check & Git commits.


## Phase 9 · Evaluations (Online Eval, RAGAS, LLM-as-a-Judge, Agent Trajectory & CI Regression)

### Pehle kya tha aur kya build kiya

Pehle sirf Phase 3 ka `evals/rag_evaluator.py` (Recall@K, MRR, Negative Rejection) tha. Phase 9 mein poora online + offline evaluation stack add kiya:
- [evals/online_evaluator.py](evals/online_evaluator.py): Live draft ko `output_guard` aur SSE stream se pehle evaluate karta hai (`groundedness`, `relevance`, `task_completion`, `tool_verified`). Unverified `₹` claims aur budget violations catch karta hai; booking/write flows par kabhi `should_retry=True` nahi karta (no duplicate writes on judge failure). [backend/app.py](backend/app.py) mein wired with allowlisted Langfuse `eval_*` metadata aur `METRICS` counters.
- [evals/judge.py](evals/judge.py): Structured Pydantic **LLM-as-a-Judge** (`groundedness`, `relevance`, `helpfulness`, `safety`, `rationale`) deterministic grounding/safety floor ke saath (offline fallback supported).
- [evals/rag_evaluator.py](evals/rag_evaluator.py): RAGAS-style offline metrics (`faithfulness`, `answer_relevance`, `context_precision`, `context_recall`) add kiye.
- [evals/agent_evaluator.py](evals/agent_evaluator.py) + [evals/agent_dataset.json](evals/agent_dataset.json): 16 multi-category + adversarial scenarios par `routing_accuracy`, `constraint_accuracy`, aur `tool_guard_accuracy` measure karta hai.
- [evals/regression.py](evals/regression.py) + [evals/baseline.json](evals/baseline.json): CI-ready regression gate jo baseline score se drop hone par `exit code 1` deta hai.

### Actual verification & baseline scores

Commands:
```powershell
..\.venv\Scripts\python.exe -B -m evals.regression
..\.venv\Scripts\python.exe -B -m unittest discover -s backend -v
```

- **RAG + RAGAS baseline (38 queries):** Recall@1/3/5 = `1.0`, MRR = `1.0`, Negative Rejection = `1.0`, Faithfulness = `1.0`, Answer Relevance = `1.0`, Context Precision = `0.9216`, Context Recall = `1.0`.
- **Agent Trajectory baseline (16 scenarios):** Routing Accuracy = `1.0`, Constraint Accuracy = `1.0`, Tool Guard Accuracy = `1.0`, Overall = `1.0`.
- **Unit & integration tests:** `40 / 40` passed (including 4 new Phase 9 tests in [backend/test_evals.py](backend/test_evals.py)).
- **Langfuse Cloud live verification:** `auth_check: True` on `https://cloud.langfuse.com` + live `v3.chat` trace pushed.

### Learning check (Phase 9)

1. Online evaluator, offline evals (RAGAS/trajectory), aur Langfuse observability mein kya difference hai?
2. `evaluate_online()` booking/write actions par `should_retry=False` kyun enforce karta hai?
3. `judge.py` mein LLM-as-a-Judge ka score deterministic safety/grounding check se capped (`min(...)`) kyun rakha gaya hai?


## End-of-Day Checkpoint · 23 Dec 2026 (6-Category Catalog, Gemini UI, Langfuse Live, Phase 9 & GitHub Release)

### Aaj kya complete & verify hua
1. **Multi-Category Price-Bracket Catalog (`backend/catalog_builder.py`):**
   - **296 verified Flipkart products** across all 6 categories (`Mobile: 118`, `Laptop: 74`, `TV: 25`, `Smartwatch: 26`, `Refrigerator: 27`, `Washing Machine: 26`) published to AstraDB revision `6b7650ef09e5...`, with **216 Flipkart product thumbnails** and clean bullet highlights.
   - Schema upgraded so `ram_gb`, `storage_gb`, and `image` are optional for non-memory categories.
2. **Production Bugs Found & Fixed During Live E2E Testing:**
   - **Groq fast model 404:** Replaced deprecated `llama-3.1-8b-instant` with active `openai/gpt-oss-20b`.
   - **LLM clarification loop & category mismatch:** Updated `shopping.py` prompt + deterministic tool fallback, and added `normalize_category` + `normalize_brand` validators in `product_tools.py`.
   - **AstraDB `$in` 100-item limit:** Updated `retrieval.py` to use revision-scoped vector search + Python post-filter when `len(eligible) > 100`.
   - **Budget-tier ranking & parallel quotes:** Prioritized valid Flipkart PIDs closest to user budget in `product_tools.py` and parallelized `validate_budget()` via `ThreadPoolExecutor` in `ingestion.py`.
   - **Technical Agent year hallucination:** Prevented LLM from appending guessed years (like `"2023"`) on `"latest"` comparisons (`macbook pro latest vs macbook air` → real M4 Pro & M5 2026 Air).
   - **LangGraph replan edge:** Fixed `graph.py` conditional edge so `unavailable` quotes trigger catalog-only reflection fallback.
3. **Gemini-Inspired Astro UI Upgrade (`frontend-astro/`):**
   - Obsidian dark theme + indigo/sapphire aurora glow (`global.css`, `Layout.astro`), Gemini 3-orb searching animation + shimmering stage text, **3 Specialist Agents** sidebar roster with live active highlight + per-message badges, **Top 2 Side-by-Side Comparison** cards with product thumbnails, feature bullets, **`Buy on Flipkart ↗`** primary CTA + **`Mock order`** secondary CTA, and collapsible extra matches (`astro build` passed, 0 errors).
4. **Langfuse Cloud Live + Phase 9 Complete:**
   - `Langfuse.auth_check() == True` on `https://cloud.langfuse.com` with live `v3.chat` trace pushed.
   - Online evaluator, RAGAS offline metrics, LLM-as-a-Judge, Agent trajectory eval, and CI regression runner (`evals/regression.py`) all passing; **`40 / 40`** backend tests passing.
5. **Phase 10 Docker / CI / GitHub Push:**
   - Hardened `.gitignore`, added `.github/workflows/ci.yml`, updated `Dockerfile` (`evals/`), and wrote interview-ready `README.md`.
   - Archived V2 cleanly to `v2-archive` branch + `v2.0` tag and pushed V3 to `origin/main` (`85d3976`) with **0 secrets leaked**.

### Next session resume plan
1. Check GitHub Actions CI run on `main` (green verification).
2. **Phase 10 Cloud Deployment:** Deploy FastAPI backend (Render/Railway/Cloud Run + managed Postgres & Redis) + Astro frontend on Vercel (`BACKEND_PUBLIC_URL`, `SESSION_SECURE_COOKIE=true`, exact `BROWSER_ORIGIN`).
3. **Learning Check Sign-offs:** Quick interview Q&A pass across Phases 1–10 so the 52-topic progress tracker in [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md) can be marked complete.
