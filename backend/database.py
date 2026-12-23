from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Integer, MetaData, String, Table, Text, func

schema = MetaData()
sessions = Table(
    "sessions", schema,
    Column("id", String(36), primary_key=True),
    Column("token_hash", String(64), unique=True, nullable=False),
    Column("expires_at", DateTime, nullable=False, index=True),
)
threads = Table(
    "threads", schema,
    Column("id", String(36), primary_key=True),
    Column("owner_id", ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("title", String(80), nullable=False),
    Column("created_at", DateTime, server_default=func.now(), nullable=False),
)
messages = Table(
    "messages", schema,
    Column("id", Integer, primary_key=True),
    Column("thread_id", ForeignKey("threads.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("role", String(12), nullable=False),
    Column("content", Text, nullable=False),
)
orders = Table(
    "mock_orders", schema,
    Column("id", String(36), primary_key=True),
    Column("owner_id", ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("listing_id", String(250), nullable=False),
    Column("title", String(500), nullable=False),
    Column("status", String(12), nullable=False),
    Column("created_at", DateTime, server_default=func.now(), nullable=False),
    CheckConstraint("status IN ('created', 'cancelled')"),
)
approvals = Table(
    "order_approvals", schema,
    Column("id", String(36), primary_key=True),
    Column("thread_id", ForeignKey("threads.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("action", String(8), nullable=False),
    Column("target_id", String(250), nullable=False),
    Column("title", String(500), nullable=False),
    Column("state", String(12), nullable=False),
    Column("expires_at", DateTime, nullable=False),
    CheckConstraint("action IN ('create', 'cancel')"),
    CheckConstraint("state IN ('pending', 'approved', 'rejected')"),
)
