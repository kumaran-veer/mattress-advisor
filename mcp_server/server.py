"""Local MCP server for mattress knowledge retrieval and ATP.

Run with:
    python -m mcp_server.server
"""

import json

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

# Load environment variables before importing application modules
load_dotenv()

from rag.retriever import search_mattress_knowledge as retrieve
from mcp_server.atp_service import query_atp

# ONE MCP server hosting multiple tools
mcp = FastMCP("mattress-commerce")


# ---------------------------------------------------------
# Tool 1: Mattress knowledge retrieval (RAG)
# ---------------------------------------------------------

@mcp.tool()
def search_mattress_knowledge(query: str, top_k: int = 4) -> str:
    """Search mattress education articles using semantic similarity.

    Use for questions about comfort, pressure relief, sleep positions,
    mattress materials and construction.

    Results are educational, NOT product catalog, live pricing,
    inventory, delivery availability or manufacturer warranties.

    Returns JSON containing source passages, identifiers and
    similarity scores.
    """

    results = retrieve(query, top_k=top_k)

    return json.dumps(
        {"query": query, "results": results},
        ensure_ascii=False
    )


# ---------------------------------------------------------
# Tool 2: ATP fulfillment feasibility
# ---------------------------------------------------------

@mcp.tool()
def check_fulfillment_feasibility(
    items: list[dict],
    postal_code: str,
    requested_delivery_date: str,
) -> dict:
    """Check delivery feasibility for mattress SKUs at a US ZIP code.

    Args:
        items:
            List of SKUs and quantities.
            Example:
            [{"sku": "2-02540M", "quantity": 1}]

        postal_code:
            Five-digit ZIP string.
            PostgreSQL uses ZIP3 for zone/DC assignment.

        requested_delivery_date:
            ISO date string YYYY-MM-DD.
            Interpreted as a deliver-BY deadline.

    Returns:
        ATP response containing request-level status
        and individual SKU fulfillment assessments.

        Request-level INVALID_REQUEST / POSTAL_CODE_NOT_FOUND
        is a valid business response, not a technical error.
    """

    return query_atp(
        items,
        postal_code,
        requested_delivery_date
    )


# ---------------------------------------------------------
# BigCommerce read-only catalog tools
# ---------------------------------------------------------

from mcp_server.bigcommerce_tools import search_products_data, product_details_data, product_variants_data

@mcp.tool()
def search_products(size: str, postal_code: str, budget: float | None = None) -> dict:
    """Find mattress SKUs by size and optional maximum price; ZIP is required for downstream ATP, not a delivery promise."""
    return search_products_data(size=size, postal_code=postal_code, budget=budget)

@mcp.tool()
def get_product_details(product_id: int) -> dict:
    """Get one BigCommerce product including its descriptions and custom fields."""
    return product_details_data(product_id)

@mcp.tool()
def get_product_variants(product_id: int) -> dict:
    """Get all SKU variants of a BigCommerce product with size options and inventory fields."""
    return product_variants_data(product_id)


# RA-01: manufacturer knowledge tools
from manufacturer_rag import runtime_retrieval as manufacturer

@mcp.tool()
def get_product_attributes(product_skus: list[str], attribute_codes: list[str] | None = None, size: str | None = None) -> dict:
    """Approved manufacturer facts by product-level SKU, with evidence and size scope. UNKNOWN is not absence."""
    return manufacturer.get_product_attributes(product_skus, attribute_codes, size)

@mcp.tool()
def filter_products(constraints: list[dict], candidate_product_skus: list[str] | None = None, size: str | None = None) -> dict:
    """Evaluate canonical attribute constraints (attribute_code, value, op eq/gte/lte, unit for numbers, optional component/relationship/material_role/material_subtype). Returns SATISFIED, NOT_SATISFIED or UNKNOWN. Not a commercial availability check."""
    return manufacturer.filter_products(constraints, candidate_product_skus, size)

@mcp.tool()
def search_manufacturer_knowledge(query: str, product_skus: list[str] | None = None, top_k: int = 5) -> dict:
    """Search approved manufacturer passages, optionally restricted to product-level SKUs. Attribute claims to manufacturer; not live commerce data."""
    return manufacturer.search_manufacturer_knowledge(query, product_skus, top_k)


# ---------------------------------------------------------
# Start MCP server
# ---------------------------------------------------------

if __name__ == "__main__":
    # stdio protocol: do not print diagnostics to stdout
    mcp.run(transport="stdio")