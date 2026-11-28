"""Lossless catalog-field normalization and non-destructive quality checks."""
from __future__ import annotations

MISSING = {'', 'na', 'n/a', 'n.a.', 'not applicable', 'not available', 'null', 'none', 'unknown', '-'}

def normalized(value):
    if value is None: return None
    value = str(value).strip()
    return None if value.casefold() in MISSING else value

def analyze(fields):
    """Preserve raw fields and report conflicting claims; never infer manufacturer truth."""
    raw = [{'name': str(f.get('name', '')), 'value': f.get('value')} for f in fields if f.get('name')]
    by_name = {f['name'].strip().casefold(): normalized(f['value']) for f in raw}
    def choose(*names):
        for name in names:
            if by_name.get(name.casefold()) is not None:
                return {'value': by_name[name.casefold()], 'field': name, 'source': 'BIGCOMMERCE_CUSTOM_FIELD'}
        return None
    canonical = {
        'firmness': choose('Firmness', 'Comfort Level', 'Comfort'),
        'construction': choose('Construction', 'Mattress Composition Type', 'Mattress Type'),
        'cooling': choose('Cooling'),
        'materials': choose('Materials', 'Material', 'Material Composition', 'Primary Material'),
    }
    extras = {name: choose(name) for name in (
        'Firmness Scale', 'Temperature Regulating', 'Cooling Scale', 'Cooling Technology',
        'Sleep Position (Suits)', 'Motion Isolation', 'Pressure Relief', 'Edge Support',
        'Mattress Thickness', 'Mattress Pillow Top Style', 'Mattress Top Style',
        'Lumbar Support Type', 'Coil Count (Queen)', 'Warranty')}
    issues = []
    if by_name.get('construction') is None and canonical['construction'] is not None:
        issues.append({'code':'CONSTRUCTION_FALLBACK', 'severity':'INFO', 'message':'Construction field missing; using a named mattress-type field'})
    if (by_name.get('cooling') or '').casefold() == 'no' and (by_name.get('temperature regulating') or '').casefold() == 'yes':
        issues.append({'code':'COOLING_TEMPERATURE_DISTINCTION', 'severity':'REVIEW', 'message':'Cooling=No and Temperature Regulating=Yes; distinct claims retained without reconciliation'})
    a, b = by_name.get('firmness'), by_name.get('firmness scale')
    if a and b and a.casefold() != b.casefold():
        issues.append({'code':'FIRMNESS_SCALE_DIFFERENCE', 'severity':'REVIEW', 'message':'Firmness and Firmness Scale differ; both values retained'})
    return {'raw_custom_fields':raw, 'canonical':canonical, 'additional_attributes':extras, 'quality_issues':issues}
