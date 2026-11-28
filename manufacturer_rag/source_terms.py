"""Shared source extraction terminology and normalization."""
import unicodedata

CLAIMS=['TECHNICAL_SPECIFICATION','MANUFACTURER_BENEFIT_CLAIM','HEALTH_RELATED_CLAIM']
SIZES=['MODEL_WIDE','TWIN','TWIN_XL','FULL','QUEEN','KING','CALIFORNIA_KING','OTHER','UNRESOLVED']
def normalized(s):
    return ' '.join(unicodedata.normalize('NFKC',s).split())
