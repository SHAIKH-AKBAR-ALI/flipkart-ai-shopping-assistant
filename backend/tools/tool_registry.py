from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from backend.retrieval import tokens
from backend.tools.product_tools import ProductSearchInput, search_products


class ComparisonInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    queries: list[Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]] = Field(min_length=2, max_length=3)


def compare_products(args: ComparisonInput, *, tracer=None):
    comparisons = []
    for query in args.queries:
        shortlist = search_products(ProductSearchInput(query=query, limit=5), tracer=tracer)
        model_terms = set(tokens(query))
        matches = [
            row for row in shortlist["results"]
            if model_terms.issubset(tokens(row["title"]))
        ]
        comparisons.append({"query": query, "results": matches[:1]})
    return {"comparisons": comparisons}


TOOLS = {
    "search_products": (ProductSearchInput, search_products, "Search phone catalog. Use max_price_inr for a budget and live_price for current quotes."),
    "compare_products": (ComparisonInput, compare_products, "Retrieve a catalog match for each of two or three named phone models."),
}
