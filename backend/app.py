from contextlib import ExitStack, asynccontextmanager, nullcontext
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from secrets import token_urlsafe
from time import monotonic, perf_counter
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, StringConstraints
from sqlalchemy import create_engine, delete, event, insert, select
from sqlalchemy.exc import SQLAlchemyError

from backend.agents.shopping import MARKET_QUERY, PRICE_QUERY, UNAVAILABLE, render_products, run_agent
from backend.cache import RedisCache, is_response_cacheable, response_cache_key
from backend.config import Settings
from backend.database import approvals, messages, schema, sessions, threads
from backend.guardrails import check_input, check_output, redact_pii, screen_input
from backend.observability import METRICS, filter_metadata
from backend.orchestration.graph import build_graph, named_comparison, needs_plan
from backend.orchestration.router import route_intent
from backend.orders import STATUS, prepare_booking, register_order_routes, store_approval
from backend.query import FOLLOW_UP, corrective_search, query_constraints, resolve_query
from backend.retrieval import CATALOG, active_snapshot, load_index, search
from backend.tools.product_tools import ProductSearchInput, search_products as run_product_search
from evals.online_evaluator import evaluate_online

SESSION_COOKIE = "flipkart_v3_session"
SESSION_LIFETIME = timedelta(days=30)
TextInput = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class ChatInput(BaseModel):
    thread_id: UUID
    message: TextInput


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def create_app(settings: Settings | None = None, tracer=None, cache: RedisCache | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if engine.dialect.name == "postgresql":
            # Serialize startup DDL when multiple workers start together.
            with engine.begin() as connection:
                connection.exec_driver_sql("SELECT pg_advisory_xact_lock(91823001)")
                schema.create_all(connection)
        else:
            schema.create_all(engine)
        app.state.tracer = tracer
        if settings.langfuse_enabled and tracer is None:
            from langfuse import get_client

            app.state.tracer = get_client()
        try:
            with ExitStack() as resources:
                checkpointer = None
                if settings.checkpoint_url:
                    from langgraph.checkpoint.postgres import PostgresSaver

                    checkpointer = resources.enter_context(PostgresSaver.from_conn_string(settings.checkpoint_url))
                    checkpointer.setup()
                app.state.shopping_graph = build_graph(app.state.tracer, checkpointer, mcp_enabled=settings.mcp_enabled)
                yield
        finally:
            if app.state.tracer is not None:
                app.state.tracer.flush()
            engine.dispose()

    app = FastAPI(title="Flipkart V3", lifespan=lifespan)
    app.state.cache = cache if cache is not None else RedisCache(settings.redis_url)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.browser_origin],
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type"],
    )
    # shortcut: process-local fixed window, use a shared limiter before multi-instance hosting.
    counts: dict[str, int] = {}
    current_window = -1

    @app.middleware("http")
    async def request_policy(request: Request, call_next):
        nonlocal current_window
        origin = request.headers.get("origin")
        if request.method in {"POST", "DELETE"} and origin and origin != settings.browser_origin:
            return JSONResponse({"detail": "Origin denied"}, status_code=403)
        if request.method in {"POST", "DELETE"} or request.url.path == "/products/search":
            bucket = int(monotonic() // 60)
            if bucket != current_window:
                counts.clear()
                current_window = bucket
            client = request.client.host if request.client else "unknown"
            counts[client] = counts.get(client, 0) + 1
            if counts[client] > 60:
                return JSONResponse({"detail": "Too many requests"}, status_code=429)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.middleware("http")
    async def trace_request(request: Request, call_next):
        tracer_client = request.app.state.tracer
        if tracer_client is None:
            return await call_next(request)
        span = tracer_client.start_observation(as_type="span", name="v3.request")
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            span.update(metadata={"status_code": status})
            span.end()

    def find_session(request: Request) -> str | None:
        token = request.cookies.get(SESSION_COOKIE)
        if not token:
            return None
        with engine.connect() as connection:
            return connection.scalar(select(sessions.c.id).where(
                sessions.c.token_hash == sha256(token.encode()).hexdigest(),
                sessions.c.expires_at > utc_now(),
            ))

    def require_session(request: Request) -> str:
        session_id = find_session(request)
        if session_id is None:
            raise HTTPException(401, "No active session")
        return session_id

    @app.post("/session")
    def start_session(request: Request, response: Response):
        session_id = find_session(request)
        if session_id is None:
            token = token_urlsafe(32)
            session_id = str(uuid4())
            with engine.begin() as connection:
                connection.execute(delete(sessions).where(sessions.c.expires_at <= utc_now()))
                connection.execute(insert(sessions).values(
                    id=session_id,
                    token_hash=sha256(token.encode()).hexdigest(),
                    expires_at=utc_now() + SESSION_LIFETIME,
                ))
            response.set_cookie(
                SESSION_COOKIE, token, httponly=True, secure=settings.secure_cookie,
                samesite="lax", max_age=int(SESSION_LIFETIME.total_seconds()),
            )
        return {"session_id": session_id}

    @app.get("/session")
    def read_session(session_id: str = Depends(require_session)):
        return {"session_id": session_id}

    @app.get("/health")
    def health():
        with engine.connect() as connection:
            connection.exec_driver_sql("SELECT 1")
        return {"status": "ok"}

    @app.get("/metrics")
    def metrics(_session_id: str = Depends(require_session)):
        return METRICS.snapshot()

    @app.post("/threads", status_code=201)
    def create_thread(session_id: str = Depends(require_session)):
        thread = {"id": str(uuid4()), "title": "New chat"}
        with engine.begin() as connection:
            connection.execute(insert(threads).values(**thread, owner_id=session_id))
        return thread

    @app.get("/threads")
    def list_threads(session_id: str = Depends(require_session)):
        with engine.connect() as connection:
            rows = connection.execute(select(threads.c.id, threads.c.title).where(
                threads.c.owner_id == session_id,
            ).order_by(threads.c.created_at.desc(), threads.c.id)).mappings()
            return [dict(row) for row in rows]

    def owned_thread(connection, thread_id: UUID, session_id: str, *, lock: bool = False) -> str:
        statement = select(threads.c.id).where(
            threads.c.id == str(thread_id), threads.c.owner_id == session_id,
        )
        if lock:
            statement = statement.with_for_update()
        owned = connection.scalar(statement)
        if owned is None:
            raise HTTPException(404, "Chat not found")
        return owned

    @app.get("/threads/{thread_id}")
    def get_thread(thread_id: UUID, session_id: str = Depends(require_session)):
        with engine.connect() as connection:
            owned = owned_thread(connection, thread_id, session_id)
            rows = connection.execute(select(messages.c.role, messages.c.content).where(
                messages.c.thread_id == owned,
            ).order_by(messages.c.id)).mappings()
            history = [dict(row) for row in rows]
            pending = connection.execute(select(
                approvals.c.id, approvals.c.action, approvals.c.target_id, approvals.c.title,
            ).where(
                approvals.c.thread_id == owned, approvals.c.state == "pending", approvals.c.expires_at > utc_now(),
            ).order_by(approvals.c.expires_at)).mappings()
            return {"messages": history, "approvals": [dict(row) for row in pending]}

    @app.delete("/threads/{thread_id}", status_code=204)
    def delete_thread(thread_id: UUID, session_id: str = Depends(require_session)):
        with engine.begin() as connection:
            result = connection.execute(delete(threads).where(
                threads.c.id == str(thread_id), threads.c.owner_id == session_id,
            ))
            if not result.rowcount:
                raise HTTPException(404, "Chat not found")

    def require_chat_thread(body: ChatInput, session_id: str = Depends(require_session)):
        with engine.connect() as connection:
            owned_thread(connection, body.thread_id, session_id)
        return session_id

    register_order_routes(app, engine, require_session, owned_thread)

    @app.get("/products/search")
    def search_products(
        request: Request,
        q: Annotated[TextInput, Query()],
        brand: Annotated[str | None, Query(min_length=1, max_length=80)] = None,
        category: Annotated[str | None, Query(min_length=1, max_length=40)] = None,
        storage_gb: Annotated[int | None, Query(gt=0)] = None,
        min_rating: Annotated[float | None, Query(ge=0, le=5)] = None,
        limit: Annotated[int, Query(ge=1, le=10)] = 5,
        max_price_inr: Annotated[Decimal | None, Query(gt=0, max_digits=9, decimal_places=2)] = None,
        _session_id: str = Depends(require_session),
    ):
        try:
            return run_product_search(
                ProductSearchInput(
                    query=q, brand=brand, category=category, storage_gb=storage_gb, min_rating=min_rating,
                    limit=limit, max_price_inr=max_price_inr,
                ),
                tracer=request.app.state.tracer,
            )
        except FileNotFoundError as error:
            if error.filename != str(CATALOG):
                raise
            raise HTTPException(503, "Phone catalog has not been published") from error

    @app.post("/chat", response_class=EventSourceResponse)
    def chat(request: Request, body: ChatInput, session_id: str = Depends(require_chat_thread)):
        input_check = check_input(body.message)
        specialist = route_intent(body.message)
        is_booking = specialist == "booking" or bool(STATUS.fullmatch(body.message))
        active_agent = (
            "guardrail" if not input_check.allowed
            else "booking" if is_booking
            else "orchestrator" if needs_plan(body.message)
            else specialist
        )
        yield ServerSentEvent(event="progress", data={"stage": "searching", "agent": active_agent})
        tracer_client = request.app.state.tracer
        observation = (
            tracer_client.start_as_current_observation(as_type="span", name="v3.chat")
            if tracer_client is not None else nullcontext()
        )
        with observation as span:
            start_time = perf_counter()
            METRICS.inc("requests.chat")
            proposal = None
            cache_hit = False
            cache_key = None
            reply = None if input_check.allowed else input_check.message
            if not input_check.allowed:
                METRICS.inc(f"guardrails.input.{input_check.category}")
            if reply is None:
                cacheable = is_response_cacheable(
                    body.message,
                    specialist=specialist,
                    has_live_price=bool(PRICE_QUERY.search(body.message)),
                    has_market_details=bool(MARKET_QUERY.search(body.message)),
                ) and not is_booking and not FOLLOW_UP.search(body.message)
                cache_key = None
                if cacheable:
                    try:
                        data, _, _ = load_index(active_snapshot())
                        cache_key = response_cache_key(session_id, data["revision"], body.message)
                        cached_reply = request.app.state.cache.get_json(cache_key, layer="response")
                        if isinstance(cached_reply, dict) and isinstance(cached_reply.get("message"), str):
                            reply = cached_reply["message"]
                            cache_hit = True
                    except OSError:
                        cache_key = None
                if reply is None:
                    try:
                        if is_booking:
                            reply, proposal = prepare_booking(body.message, engine, session_id, tracer_client)
                        else:
                            reply = shopping_reply(body, session_id, tracer_client)
                    except (ValueError, OSError, RuntimeError):
                        METRICS.record_error("chat")
                        reply = UNAVAILABLE
            online_eval = evaluate_online(
                body.message,
                reply or "",
                specialist=active_agent,
                is_booking=is_booking,
                has_write=bool(proposal),
                input_blocked=not input_check.allowed,
            )
            METRICS.inc("eval.online.passed" if online_eval.passed else "eval.online.failed")
            if not online_eval.passed and online_eval.should_retry and not cache_hit:
                if reply and not reply.startswith("I could only verify part of the request."):
                    reply = f"I could only verify part of the request.\n\n{reply}"
            output_check = check_output(reply)
            reply = output_check.sanitized_text
            if not output_check.allowed:
                METRICS.inc(f"guardrails.output.{output_check.reason}")
            elif not cache_hit and input_check.allowed and online_eval.passed and cache_key and reply != UNAVAILABLE:
                request.app.state.cache.set_json(cache_key, {"message": reply}, settings.cache_ttl_response)
            elapsed_ms = round((perf_counter() - start_time) * 1000, 2)
            METRICS.record_latency("chat", elapsed_ms)
            chat_meta = filter_metadata({
                "specialist": active_agent,
                "input_guard": None if input_check.allowed else input_check.category,
                "output_guard": None if output_check.allowed else output_check.reason,
                "cache_hit": True if cache_hit else None,
                "cache_layer": "response" if cache_hit else None,
                "eval_passed": online_eval.passed,
                "eval_groundedness": online_eval.groundedness,
                "eval_relevance": online_eval.relevance,
                "eval_task_completion": online_eval.task_completion,
            })
            try:
                with engine.begin() as connection:
                    thread_id = owned_thread(connection, body.thread_id, session_id, lock=True)
                    if proposal:
                        store_approval(connection, thread_id, proposal)
                    connection.execute(insert(messages), [
                        {"thread_id": thread_id, "role": "user", "content": redact_pii(body.message)},
                        {"thread_id": thread_id, "role": "assistant", "content": reply},
                    ])
            except (HTTPException, SQLAlchemyError):
                METRICS.record_error("chat_save")
                if span is not None:
                    span.update(metadata={"outcome": "save_failed", **chat_meta}, level="ERROR")
                saved = False
            else:
                if span is not None:
                    span.update(metadata={"outcome": "saved", **chat_meta})
                saved = True
        if saved:
            yield ServerSentEvent(event="final", data={"message": reply, "agent": active_agent})
        else:
            yield ServerSentEvent(event="error", data={"message": "Chat could not be saved."})

    def shopping_reply(body, session_id, trace):
        history = []
        if FOLLOW_UP.search(body.message):
            with engine.connect() as connection:
                thread_id = owned_thread(connection, body.thread_id, session_id)
                history = list(connection.scalars(select(messages.c.content).where(
                    messages.c.thread_id == thread_id, messages.c.role == "user",
                ).order_by(messages.c.id.desc()).limit(3)))
            history = [message for message in reversed(history) if screen_input(message) is None]
        query = resolve_query(body.message, history)
        model_enabled = bool(settings.groq_api_key or settings.openai_api_key)
        if needs_plan(query) or (not model_enabled and named_comparison(query)):
            config = {"recursion_limit": 12, "configurable": {"thread_id": f"{session_id}:{body.thread_id}:{uuid4()}"}}
            return app.state.shopping_graph.invoke({"query": query}, config=config)["answer"]
        if model_enabled:
            return run_agent(query, settings, tracer=trace)
        filters = query_constraints(query)
        if settings.mcp_enabled or filters or PRICE_QUERY.search(query) or MARKET_QUERY.search(query):
            args = ProductSearchInput(query=query, limit=3, live_price=bool(PRICE_QUERY.search(query)),
                                      market_details=bool(MARKET_QUERY.search(query)), **filters)
            if settings.mcp_enabled:
                from backend.tools.mcp_client import invoke

                result = invoke("product", "search_products", args.model_dump(mode="json"))
            else:
                result = run_product_search(args, tracer=trace)
        else:
            result = corrective_search(search, query, limit=3, tracer=trace)
        return render_products(result, technical=route_intent(query) == "technical")

    return app


app = create_app()
