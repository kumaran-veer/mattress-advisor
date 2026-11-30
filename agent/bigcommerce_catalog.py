"""Read-only BigCommerce V3 catalog adapter; no network access at import time."""
from __future__ import annotations
import json, os, re
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from agent.catalog_candidate_contract import CandidateBatch, make_candidate
from agent.catalog_policy import normalize_mattress_size, catalog_ready
from agent.catalog_attribute_quality import analyze, normalized

BASE = 'https://api.bigcommerce.com/stores/{store_hash}/v3'

class BigCommerceCatalogError(RuntimeError):
    pass

class BigCommerceCatalogAdapter:
    def __init__(self, store_hash=None, access_token=None, transport=None):
        self.store_hash = store_hash or os.environ.get('BIGCOMMERCE_STORE_HASH')
        self.access_token = access_token or os.environ.get('BIGCOMMERCE_ACCESS_TOKEN')
        if not self.store_hash or not re.fullmatch(r'[a-zA-Z0-9]+', self.store_hash):
            raise ValueError('A valid BigCommerce store hash is required')
        if not self.access_token:
            raise ValueError('BIGCOMMERCE_ACCESS_TOKEN is required')
        self.transport = transport or self._request

    def _request(self, path, params):
        url = BASE.format(store_hash=self.store_hash) + path + '?' + urlencode(params)
        req = Request(url, headers={'X-Auth-Token': self.access_token, 'Accept': 'application/json'})
        try:
            with urlopen(req, timeout=20) as response:
                return json.load(response)
        except Exception as exc:
            raise BigCommerceCatalogError(f'BigCommerce request failed for {path}: {type(exc).__name__}') from exc

    def _pages(self, path, **params):
        page = 1
        while True:
            result = self.transport(path, {**params, 'limit': 250, 'page': page})
            records = result.get('data', [])
            if not isinstance(records, list):
                raise BigCommerceCatalogError(f'Unexpected response from {path}')
            yield from records
            pagination = result.get('meta', {}).get('pagination', {})
            total_pages = pagination.get('total_pages')
            if total_pages is not None:
                if page >= int(total_pages): break
            elif len(records) < 250:
                break
            page += 1

    def fetch_products(self):
        return list(self._pages('/catalog/products', include='variants,custom_fields'))

    def fetch_variants(self, product_id):
        return list(self._pages(f'/catalog/products/{product_id}/variants'))

    def fetch_custom_fields(self, product_id):
        return list(self._pages(f'/catalog/products/{product_id}/custom-fields'))

    @staticmethod
    def _size(variant):
        for option in variant.get('option_values') or []:
            name = str(option.get('option_display_name') or option.get('option_name') or '').lower()
            if name in ('size', 'mattress size', 'bed size'):
                return normalize_mattress_size(str(option.get('label') or ''))
        return None

    @staticmethod
    def _custom_map(fields):
        return {str(f.get('name', '')).strip().lower(): str(f.get('value', '')).strip()
                for f in fields if f.get('name')}

    def candidates(self, size, postal_code, budget=None, currency='USD'):
        """Returns a CandidateBatch. No delivery promise or ZIP-level ATP is inferred.

        A SKU is AVAILABLE only if explicit inventory tracking confirms positive stock.
        This does not establish deliverability to the supplied ZIP.
        """
        if not catalog_ready({'size': size, 'postal_code': postal_code}):
            raise ValueError('Valid mattress size and five-digit ZIP required')
        normalized_size = normalize_mattress_size(size)
        max_price = Decimal(str(budget)) if budget is not None else None
        records, warnings = [], []
        self.product_evidence = {}
        from agent.brand_preferences import manufacturer_brands
        manufacturers = manufacturer_brands()
        products = self.fetch_products()
        brand_names = {brand['id']: brand['name'].strip().upper()
                       for brand in self._pages('/catalog/brands')} if any(p.get('brand_id') for p in products) else {}
        manufacturer_by_sku = {sku: name for name, skus in manufacturers.items() for sku in skus}
        for product in products:
            pid = product['id']
            if product.get('is_visible') is False:
                continue
            variants = self.fetch_variants(pid)  # paginated authoritative variant list
            fields = product.get("custom_fields")
            if not isinstance(fields, list):
                fields = self.fetch_custom_fields(pid)
            quality = analyze(fields)
            self.product_evidence[str(pid)] = quality
            canon = quality['canonical']
            firmness = canon['firmness']['value'] if canon['firmness'] else None
            construction = canon['construction']['value'] if canon['construction'] else None
            cooling = canon['cooling']['value'] if canon['cooling'] else None
            materials_raw = canon['materials']['value'] if canon['materials'] else None
            materials = [x.strip() for x in re.split(r'[,;]', materials_raw) if normalized(x)] if materials_raw else []
            attrs = {key: {'status': 'VERIFIED', 'source': f"bigcommerce:product:{pid}:custom_field:{canon[key]['field']}"}
                     for key, value in [('firmness', firmness), ('construction', construction),
                                        ('cooling', cooling), ('materials', materials)] if value}
            for variant in variants:
                if self._size(variant) != normalized_size:
                    continue
                sku = variant.get('sku')
                if not sku:
                    warnings.append(f'Product {pid}: variant without SKU skipped')
                    continue
                price = variant.get('price')
                if price is None:
                    price = product.get('price')
                if max_price is not None and price is not None and Decimal(str(price)) > max_price:
                    continue
                tracking = product.get('inventory_tracking')
                level = variant.get('inventory_level') if tracking == 'variant' else product.get('inventory_level') if tracking == 'product' else None
                availability = 'UNKNOWN'
                if tracking in ('variant', 'product') and level is not None:
                    availability = 'AVAILABLE' if int(level) > 0 else 'UNAVAILABLE'
                records.append(make_candidate({
                    'sku': sku, 'product_id': str(pid),
                    'product_sku': product.get('sku') or None, 'name': product.get('name', ''),
                    'brand_id': product.get('brand_id'),
                    'brand_name': (brand_names.get(product['brand_id']) if product.get('brand_id')
                                   else manufacturer_by_sku.get(product.get('sku'))),
                    'size': normalized_size, 'price': price, 'currency': currency,
                    'availability': availability, 'firmness': firmness, 'construction': construction,
                    'cooling': cooling, 'materials': materials, 'attributes': attrs,
                    'source_system': 'BIGCOMMERCE',
                }))
        return CandidateBatch(tuple(records), normalized_size, postal_code,
                              datetime.now(timezone.utc).isoformat(), 'BIGCOMMERCE', tuple(warnings))
