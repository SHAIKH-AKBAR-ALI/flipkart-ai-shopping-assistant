import os
import sys
from uuid import UUID

import httpx
from mcp.server.fastmcp import FastMCP

from backend.ingestion import validate_budget
from backend.tools.product_tools import ProductSearchInput
from backend.tools.tool_registry import TOOLS


def make_server(kind):
    server = FastMCP(f"flipkart-{kind}")
    if kind == "product":
        @server.tool()
        def search_products(arguments: dict) -> dict:
            """Search the catalog with structured product filters."""
            return TOOLS["search_products"][1](ProductSearchInput.model_validate(arguments))

        @server.tool()
        def compare_products(arguments: dict) -> dict:
            """Retrieve evidence for named products."""
            schema, execute, _ = TOOLS["compare_products"]
            return execute(schema.model_validate(arguments))

        @server.tool()
        def get_specs(query: str) -> dict:
            """Get catalog specifications and sources for a named product."""
            return TOOLS["search_products"][1](ProductSearchInput(query=query, limit=3))
    elif kind == "market":
        def quote(listing_id, *, include_market=False):
            results, status = validate_budget([{"id": listing_id}], None, include_market=include_market)
            return {"status": status, "quote": results[0]["quote"] if results else None}

        @server.tool()
        def get_live_price(listing_id: str) -> dict:
            """Get a timestamped price for one exact Flipkart listing."""
            return quote(listing_id)

        @server.tool()
        def get_offers(listing_id: str) -> dict:
            """Get observed offers, EMI and stock for one exact listing."""
            return quote(listing_id, include_market=True)

        @server.tool()
        def check_stock(listing_id: str) -> dict:
            """Get stock when the provider reports it."""
            result = quote(listing_id, include_market=True)
            stock = (result["quote"] or {}).get("market", {}).get("stock")
            return {**result, "stock": stock}
    elif kind == "order":
        def request(method, path, **kwargs):
            # The browser session stays in the trusted MCP host environment.
            token = os.environ["ORDER_MCP_SESSION_TOKEN"]
            with httpx.Client(
                base_url=os.getenv("ORDER_MCP_API_URL", "http://127.0.0.1:8001"),
                cookies={"flipkart_v3_session": token}, timeout=8,
            ) as client:
                response = client.request(method, path, **kwargs)
                if not response.is_success:
                    return {"error": "Order request unavailable", "status_code": response.status_code}
                return response.json()

        @server.tool()
        def get_order_status(order_id: UUID) -> dict:
            """Read an order in the authorized anonymous session."""
            return request("GET", f"/orders/{order_id}")

        @server.tool()
        def get_approval(thread_id: UUID) -> dict:
            """Read pending mock order actions for the authorized chat."""
            return request("GET", f"/threads/{thread_id}")
    else:
        raise ValueError("Unknown MCP server")
    return server


if __name__ == "__main__":
    make_server(sys.argv[1]).run(transport="stdio")
