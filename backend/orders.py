from datetime import datetime, timedelta, timezone
import re
from typing import Literal
from uuid import UUID, uuid4

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import insert, select, update

from backend.database import approvals, messages, orders
from backend.retrieval import active_snapshot, load_index
from backend.tools.product_tools import ProductSearchInput, search_products


ORDER_REFERENCE = r"([0-9a-f-]{36})"
BUY = re.compile(r"^(?:(?:please|i want to) )?(?:buy|purchase|book)\s+(.+?)[.!]?$", re.I)
CANCEL = re.compile(rf"^cancel (?:my )?order\s+{ORDER_REFERENCE}[.!]?$", re.I)
STATUS = re.compile(rf"^(?:check |show |track )?(?:my )?order(?: status)?\s+{ORDER_REFERENCE}[.!]?$", re.I)


def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ApprovalInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]


def owned_order(connection, order_id, session_id):
    return connection.execute(select(orders).where(
        orders.c.id == str(order_id), orders.c.owner_id == session_id,
    )).mappings().first()


def prepare_booking(message, engine, session_id, tracer):
    cancel = CANCEL.fullmatch(message)
    status = STATUS.fullmatch(message)
    if cancel or status:
        with engine.connect() as connection:
            order = owned_order(connection, (cancel or status)[1], session_id)
        if not order:
            return "Mock order not found in this session.", None
        if status or order["status"] == "cancelled":
            return f"Mock order {order['id']} is {order['status']}.", None
        return "Review and approve the cancellation below.", ("cancel", order["id"], order["title"])
    buy = BUY.fullmatch(message)
    if not buy:
        return "For a mock order, send 'buy' followed by a product name or listing ID. For status or cancellation, include the order ID.", None
    query = buy[1].strip()
    _, catalog, _ = load_index(active_snapshot())
    selected = next((product for product in catalog if product.id.casefold() == query.casefold()), None)
    if selected:
        return "Review and approve the mock order below.", ("create", selected.id, selected.title)
    matches = search_products(ProductSearchInput(query=query, limit=3), tracer=tracer)["results"]
    if not matches:
        return "No matching catalog listing found. Try the exact model name.", None
    return "\n".join([
        "Choose a listing for your mock order. Send 'buy' followed by its listing ID.",
        *(f"{row['title']} · {row['id']}" for row in matches),
    ]), None


def register_order_routes(app, engine, require_session, owned_thread):
    @app.get("/orders/{order_id}")
    def read_order(order_id: UUID, session_id: str = Depends(require_session)):
        with engine.connect() as connection:
            order = owned_order(connection, order_id, session_id)
        if not order:
            raise HTTPException(404, "Order not found")
        return {key: order[key] for key in ("id", "listing_id", "title", "status", "created_at")}

    @app.post("/threads/{thread_id}/approvals/{approval_id}")
    def decide(thread_id: UUID, approval_id: UUID, body: ApprovalInput, session_id: str = Depends(require_session)):
        with engine.begin() as connection:
            thread = owned_thread(connection, thread_id, session_id, lock=True)
            condition = (approvals.c.id == str(approval_id)) & (approvals.c.thread_id == thread)
            new_state = "approved" if body.decision == "approve" else "rejected"
            proposal = connection.execute(update(approvals).where(
                condition, approvals.c.state == "pending", approvals.c.expires_at > utc_now(),
            ).values(state=new_state).returning(approvals)).mappings().first()
            if proposal is None:
                previous = connection.execute(select(approvals).where(condition)).mappings().first()
                if previous is None:
                    raise HTTPException(404, "Approval not found")
                if previous["state"] != new_state:
                    raise HTTPException(409, "Approval expired or already resolved")
                return {"state": new_state}
            if new_state == "rejected":
                reply = "Mock order action rejected."
            elif proposal["action"] == "create":
                connection.execute(insert(orders).values(
                    id=str(approval_id), owner_id=session_id, listing_id=proposal["target_id"],
                    title=proposal["title"], status="created",
                ))
                reply = f"Mock order {approval_id} created for {proposal['title']}."
            else:
                updated_order = connection.execute(update(orders).where(
                    orders.c.id == proposal["target_id"], orders.c.owner_id == session_id,
                    orders.c.status == "created",
                ).values(status="cancelled"))
                if not updated_order.rowcount:
                    raise HTTPException(409, "Mock order unavailable for cancellation")
                reply = f"Mock order {proposal['target_id']} cancelled."
            connection.execute(insert(messages).values(thread_id=thread, role="assistant", content=reply))
        return {"state": new_state}


def store_approval(connection, thread_id, proposal):
    action, target_id, title = proposal
    existing = connection.scalar(select(approvals.c.id).where(
        approvals.c.thread_id == thread_id, approvals.c.action == action, approvals.c.target_id == target_id,
        approvals.c.state == "pending", approvals.c.expires_at > utc_now(),
    ))
    if existing:
        return
    connection.execute(insert(approvals).values(
        id=str(uuid4()), thread_id=thread_id, action=action, target_id=target_id,
        title=title, state="pending", expires_at=utc_now() + timedelta(minutes=15),
    ))
