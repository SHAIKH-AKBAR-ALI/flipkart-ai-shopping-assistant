from dataclasses import dataclass
from os import getenv


@dataclass(frozen=True)
class Settings:
    database_url: str = "postgresql+psycopg://flipkart:flipkart_local@127.0.0.1:55432/flipkart"
    browser_origin: str = "http://localhost:4321"
    secure_cookie: bool = True
    langfuse_enabled: bool = False
    groq_api_key: str = ""
    agent_model: str = "openai/gpt-oss-120b"
    groq_fast_model: str = "openai/gpt-oss-20b"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    mcp_enabled: bool = False
    checkpoint_url: str = ""
    redis_url: str = ""
    cache_ttl_retrieval: int = 300
    cache_ttl_price: int = 120
    cache_ttl_response: int = 180

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=getenv("DATABASE_URL", cls.database_url),
            browser_origin=getenv("BROWSER_ORIGIN", cls.browser_origin),
            secure_cookie=getenv("SESSION_SECURE_COOKIE", "true").lower() != "false",
            langfuse_enabled=bool(getenv("LANGFUSE_PUBLIC_KEY") and getenv("LANGFUSE_SECRET_KEY")),
            groq_api_key=getenv("GROQ_API_KEY", ""),
            agent_model=getenv("GROQ_AGENT_MODEL", cls.agent_model),
            groq_fast_model=getenv("GROQ_FAST_MODEL", cls.groq_fast_model),
            openai_api_key=getenv("OPENAI_API_KEY", ""),
            openai_model=getenv("OPENAI_AGENT_MODEL", cls.openai_model),
            mcp_enabled=getenv("MCP_ENABLED", "false").lower() == "true",
            checkpoint_url=getenv("CHECKPOINT_DATABASE_URL", ""),
            redis_url=getenv("REDIS_URL", ""),
            cache_ttl_retrieval=int(getenv("CACHE_TTL_RETRIEVAL", str(cls.cache_ttl_retrieval))),
            cache_ttl_price=int(getenv("CACHE_TTL_PRICE", str(cls.cache_ttl_price))),
            cache_ttl_response=int(getenv("CACHE_TTL_RESPONSE", str(cls.cache_ttl_response))),
        )
