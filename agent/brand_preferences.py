"""Approved manufacturer identities and catalog-backed brand matching."""
import json
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def manufacturer_brands():
    path = Path(__file__).resolve().parents[1] / "manifests/source_manifest_v4.json"
    if not path.is_file():
        return {}
    vendors = json.loads(path.read_text())["vendors"]
    return {
        vendor["vendor_id"]: frozenset(
            model["product_sku"] for document in vendor["documents"]
            for collection in document["collections"] for model in collection["models"]
        )
        for vendor in vendors
    }


def filter_brand(candidates, brand):
    if not brand or brand.get("mode") != "ONLY":
        return candidates
    return [candidate for candidate in candidates if candidate.get("brand_name") == brand["name"]]
