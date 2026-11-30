"""Explicit guest cart writes for the confirmed BigCommerce test store."""
import json
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import UUID

from agent.bigcommerce_catalog import BASE, BigCommerceCatalogAdapter, BigCommerceCatalogError


class CartError(RuntimeError):
    pass


def cart_view_url(cart_id, *, catalog=None, send=urlopen):
    """Mint a fresh, single-use storefront URL when the shopper opens the cart."""
    catalog = catalog if catalog is not None else BigCommerceCatalogAdapter()
    request = Request(
        BASE.format(store_hash=catalog.store_hash) + f"/carts/{UUID(cart_id)}/redirect_urls",
        data=b"{}", method="POST",
        headers={"X-Auth-Token": catalog.access_token, "Content-Type": "application/json",
                 "Accept": "application/json"},
    )
    try:
        with send(request, timeout=20) as response:
            url = json.load(response)["data"]["cart_url"]
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Invalid storefront cart URL")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise CartError("BigCommerce could not open your cart. Try View Cart again.") from exc
    return url


def add_cart_item(product_id, sku, cart_id=None, *, catalog=None, send=urlopen):
    product_id = int(product_id)
    try:
        catalog = catalog if catalog is not None else BigCommerceCatalogAdapter()
        variants = catalog.fetch_variants(product_id)
    except (BigCommerceCatalogError, ValueError) as exc:
        raise CartError("The test-store variant lookup is unavailable.") from exc
    matches = [variant for variant in variants if variant.get("sku") == sku]
    if len(matches) != 1 or not matches[0].get("id") or matches[0].get("purchasing_disabled"):
        raise CartError("The selected variant is unavailable in the test store.")
    path = f"/carts/{UUID(cart_id)}/items" if cart_id else "/carts"
    body = {"line_items": [{"product_id": product_id, "variant_id": int(matches[0]["id"]), "quantity": 1}]}
    request = Request(BASE.format(store_hash=catalog.store_hash) + path,
                      data=json.dumps(body).encode(), method="POST",
                      headers={"X-Auth-Token": catalog.access_token,
                               "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with send(request, timeout=20) as response:
            data = json.load(response)["data"]
    except HTTPError as exc:
        raise CartError(f"BigCommerce declined the test cart request (HTTP {exc.code}).") from None
    except OSError as exc:
        raise CartError("BigCommerce did not confirm the add. Check the cart before retrying.") from exc
    cart = str(UUID(data["id"]))
    items = data["line_items"].get("physical_items", [])
    if not any(str(item.get("variant_id")) == str(matches[0]["id"]) for item in items):
        raise CartError("BigCommerce did not confirm the selected variant.")
    return cart, sum(int(item.get("quantity", 0)) for item in items)
