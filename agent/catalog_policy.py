"""Catalog retrieval requires a size-level SKU and five-digit US delivery ZIP.
Optional preferences and delivery dates do not gate retrieval.
"""
import re

# Canonical values accepted by the mattress catalog. No invented default size.
MATTRESS_SIZES = frozenset({'twin', 'twin xl', 'full', 'queen', 'king', 'california king'})
SIZE_ALIASES = {'twin_xl': 'twin xl', 'twin-xl': 'twin xl',
                'cal king': 'california king', 'cal_king': 'california king',
                'california_king': 'california king', 'double': 'full'}

def normalize_mattress_size(value):
    if not isinstance(value, str):
        return None
    key = re.sub(r'\s+', ' ', value.strip().lower())
    key = SIZE_ALIASES.get(key, key)
    return key if key in MATTRESS_SIZES else None

def catalog_size_ready(requirements: dict) -> bool:
    return normalize_mattress_size((requirements or {}).get('size')) is not None

def catalog_zip_ready(requirements: dict) -> bool:
    postal = (requirements or {}).get('postal_code')
    return isinstance(postal, str) and re.fullmatch(r'[0-9]{5}', postal) is not None

def catalog_missing_requirements(requirements: dict) -> list[str]:
    missing = []
    if not catalog_size_ready(requirements):
        missing.append('size')
    if not catalog_zip_ready(requirements):
        missing.append('postal_code')
    return missing

def catalog_ready(requirements: dict) -> bool:
    return not catalog_missing_requirements(requirements)

def validate_catalog_action(action: str, requirements: dict) -> list[str]:
    if action != 'NEED_CATALOG':
        return []
    return ['catalog_requires_valid_' + key for key in catalog_missing_requirements(requirements)]
