"""Catalog-only product detail cards for the loopback advisor."""
from urllib.parse import urlsplit

from agent.bigcommerce_catalog import BigCommerceCatalogAdapter

DETAIL_FIELDS = {
    "firmness": ("Firmness", "firmness"), "construction": ("Construction", "layers"),
    "materials": ("Materials", "leaf"), "cooling": ("Cooling", "snowflake"),
    "temperature regulating": ("Temperature regulation", "snowflake"),
    "sleep position (suits)": ("Sleep position", "moon"),
    "motion isolation": ("Motion isolation", "layers"), "pressure relief": ("Pressure relief", "check"),
    "edge support": ("Edge support", "layers"), "mattress thickness": ("Thickness", "ruler"),
    "warranty": ("Warranty", "shield"), "adjustable base compatible": ("Adjustable base", "check"),
    "adjustable base friendly": ("Adjustable base", "check"),
}


def catalog_image(url):
    if not isinstance(url, str):
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    host = parsed.hostname or ""
    if (parsed.scheme == "https" and parsed.netloc == host
            and host.endswith((".bigcommerce.com", ".bigcommercecdn.com"))):
        return url
    return None


def product_card_details(product_id, sku, adapter=None):
    """Prefer the exact SKU image, then the same parent product's catalog image."""
    adapter = adapter or BigCommerceCatalogAdapter()
    if not str(product_id).isdigit() or int(product_id) <= 0:
        return {}
    prefix = f"/catalog/products/{int(product_id)}"
    product = adapter.transport(prefix, {"include": "images,custom_fields"}).get("data") or {}
    variant = next((item for item in adapter.fetch_variants(int(product_id)) if item.get("sku") == sku), None)
    if not variant or product.get("is_visible") is False:
        return {}
    image = catalog_image(variant.get("image_url"))
    if not image:
        images = product.get("images") or list(adapter._pages(f"{prefix}/images"))
        for item in sorted(images, key=lambda row: not row.get("is_thumbnail")):
            image = catalog_image(item.get("url_standard") or item.get("url_zoom") or item.get("url_thumbnail"))
            if image:
                break
    fields = product.get("custom_fields")
    if not isinstance(fields, list):
        fields = adapter.fetch_custom_fields(int(product_id))
    values = {str(field.get("name", "")).strip().lower(): str(field.get("value") or "").strip() for field in fields}
    details = [{"label": label, "icon": icon, "value": values[name]}
               for name, (label, icon) in DETAIL_FIELDS.items() if values.get(name)]
    return {"image": image, "details": details, "size": adapter._size(variant)}


def mark_catalog_matches(details, requirements):
    """Highlight only matches that the card's own catalog data confirms."""
    for detail in details:
        label, value = detail["label"], detail["value"].casefold()
        for requirement in requirements:
            codes = requirement.get("attribute_codes", [])
            if label == "Firmness" and "overall_firmness" in codes:
                target = requirement.get("firmness_target", "UNSPECIFIED").casefold().replace("_", " ")
                if value.replace("-", " ") == target:
                    detail["matched"] = True
            if label == "Sleep position" and requirement.get("sleep_position", "").casefold() in {
                word for word in value.split() if word in {"side", "back", "stomach"}
            }:
                detail["matched"] = True
            if label == "Adjustable base" and "adjustable_base_compatible" in codes and value == "yes":
                detail["matched"] = True
