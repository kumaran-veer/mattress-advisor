"""Conservative contextual checks retained from reconciliation."""
import re
from .structured_vocabulary import norm
def mapping_ok(a,code,v):
    q=norm(' '.join(e['quote'] for e in v['evidence']))
    patterns={'POCKETED':r'individually wrapped coils|pocket coil','INDIVIDUALLY_POCKETED_COILS':r'individually wrapped coils|nested pocketed coil','EURO_TOP':r'\beurotop\b','GRAPHITE_STRIPS':r'graphite strips','PHASE_CHANGE_MATERIAL':r'phase change','POLYETHYLENE':r'polyethylene.*(?:knit )?cover','FOAM_ENCASEMENT':r'foam encased.*edge','PLATFORM':r'compatible with platform bases','ADJUSTABLE':r'compatible with.*adjustable bases'}
    return bool(re.search(patterns[code],q)) and (a!='foundation_requirements' or v['relationship']=='COMPATIBLE')

def coil_scope(v):
    q=norm(' '.join(e['quote'] for e in v['evidence']))
    if re.search(r'micro\s*coil count',q):
        v['component']='MICROCOILS'; v['relationship']='UNSPECIFIED'
    return v

