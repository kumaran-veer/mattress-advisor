"""Read-only manufacturer-v2 retrieval. No generative model calls."""
import os
import math
from decimal import Decimal

MODEL = 'text-embedding-3-small'
SIZES = {'TWIN','TWIN_XL','FULL','QUEEN','KING','CAL_KING','SPLIT_KING','SPLIT_CAL_KING'}

def size_code(size):
    if size is None: return None
    s = size.strip().upper().replace('-', '_').replace(' ', '_')
    s = {'DOUBLE':'FULL','TWINXL':'TWIN_XL','CALIFORNIA_KING':'CAL_KING'}.get(s,s)
    if s not in SIZES: raise ValueError('Unsupported mattress size')
    return s

def strings(values, name):
    if not isinstance(values,list) or not 1 <= len(values) <= 100 or any(not isinstance(x,str) or not x.strip() for x in values):
        raise ValueError(name+' must contain 1–100 nonempty strings')
    return list(dict.fromkeys(values))

def query(sql, params=()):
    import psycopg
    from psycopg.rows import dict_row
    dsn = os.getenv('KNOWLEDGE_DATABASE_URL') or os.environ['DATABASE_URL']
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        conn.execute('SET LOCAL statement_timeout = 15000')
        return conn.execute(sql, params).fetchall()

def applicable(v, size):
    return v['applicability']=='MODEL_WIDE' or (size is not None and v['applicability']=='SIZE_SPECIFIC' and v['size_code']==size)

def get_product_attributes(product_skus, attribute_codes=None, size=None):
    skus = strings(product_skus,'product_skus'); size = size_code(size)
    defs = query('SELECT attribute_code, definition FROM knowledge.attribute_definition ORDER BY attribute_code')
    definitions = {d['attribute_code']:d['definition'] for d in defs}
    codes = strings(attribute_codes,'attribute_codes') if attribute_codes is not None else list(definitions)
    if set(codes)-definitions.keys(): raise ValueError('Unknown attribute code')
    products = query('SELECT * FROM knowledge.manufacturer_product WHERE product_sku = ANY(%s) ORDER BY product_sku',(skus,))
    rows = query('''SELECT v.*, COALESCE((SELECT jsonb_agg(jsonb_build_object('evidence_id',e.evidence_id,'quote',e.quote,'document_id',s.document_id,'filename',d.filename,'page',s.page_number) ORDER BY e.evidence_id,e.quote) FROM knowledge.attribute_value_evidence e JOIN knowledge.source_evidence s USING(evidence_id) JOIN knowledge.source_document d USING(document_id) WHERE e.value_id=v.value_id),'[]'::jsonb) AS evidence,
    ARRAY(SELECT dep.dependency_id FROM knowledge.attribute_value_dependency dep JOIN knowledge.runtime_attributes a ON a.value_id=dep.dependency_id WHERE dep.value_id=v.value_id ORDER BY dep.dependency_id) AS dependency_ids
    FROM knowledge.runtime_attributes v WHERE v.product_sku=ANY(%s) AND v.attribute_code=ANY(%s) ORDER BY v.product_sku,v.attribute_code,v.value_id''',(skus,codes))
    for r in rows:
        if isinstance(r['value_number'],Decimal): r['value_number']=float(r['value_number'])
    for p in products:
        p['attributes']={}
        for c in codes:
            vals=[r for r in rows if r['product_sku']==p['product_sku'] and r['attribute_code']==c and (size is None or applicable(r,size))]
            p['attributes'][c]={'status':'KNOWN' if vals else 'UNKNOWN','values':vals,'definition':definitions[c]}
    return {'size':size,'products':products,'unmapped_product_skus':[s for s in skus if s not in {p['product_sku'] for p in products}]}

# Positive evidence only for multivalued attributes; absence is not disproof.
def evaluate(attribute, constraint, size=None):
    op=constraint.get('op','eq'); target=constraint['value']; unit=constraint.get('unit')
    if op not in {'eq','gte','lte'}: raise ValueError('Unsupported operator')
    if type(target) not in (str,int,float,bool) or (type(target) is float and not math.isfinite(target)): raise ValueError('Invalid constraint value')
    if op!='eq' and type(target) not in (int,float): raise ValueError('Numeric comparison required')
    vals=[]
    for v in attribute['values']:
        if not applicable(v,size): continue
        if any(v.get(k)!=constraint[k] for k in ('component','relationship','material_role','material_subtype') if k in constraint): continue
        actual=next((v[k] for k in ('value_code','value_number','value_boolean') if v[k] is not None),None)
        if type(target) is bool:
            if type(actual) is not bool: continue
        elif type(target) in (int,float):
            if type(actual) not in (int,float) or not unit or v['unit_code']!=unit: continue
        elif not isinstance(actual,str): continue
        match=actual==target if op=='eq' else actual>=target if op=='gte' else actual<=target
        vals.append((match,v))
    yes=[v for m,v in vals if m]; no=[v for m,v in vals if not m]
    single=attribute['definition'].get('cardinality')=='single' or type(target) is bool
    # Conflicting single-valued evidence is not a confirmed match.
    status='UNKNOWN'
    if yes and not (single and no): status='SATISFIED'
    elif no and not yes and single: status='NOT_SATISFIED'
    return {'status':status,'matching_value_ids':[v['value_id'] for v in yes],'other_value_ids':[v['value_id'] for v in no]}

def filter_products(constraints, candidate_product_skus=None, size=None):
    if not isinstance(constraints,list) or not 1<=len(constraints)<=22: raise ValueError('Supply 1–22 constraints')
    for c in constraints:
        if not isinstance(c,dict) or not {'attribute_code','value'}<=c.keys() or set(c)-{'attribute_code','value','op','unit','component','relationship','material_role','material_subtype'}: raise ValueError('Invalid constraint fields')
        evaluate({'values':[],'definition':{}},c)
    size=size_code(size)
    skus=candidate_product_skus if candidate_product_skus is not None else [r['product_sku'] for r in query('SELECT product_sku FROM knowledge.manufacturer_product ORDER BY product_sku')]
    if not skus and candidate_product_skus is None: return {'products':[],'size':size}
    data=get_product_attributes(skus,list(dict.fromkeys(c['attribute_code'] for c in constraints)),size)
    out=[]
    for p in data['products']:
        results=[dict(constraint=c,**evaluate(p['attributes'][c['attribute_code']],c,size)) for c in constraints]
        statuses={r['status'] for r in results}
        status='NOT_SATISFIED' if 'NOT_SATISFIED' in statuses else 'UNKNOWN' if 'UNKNOWN' in statuses else 'SATISFIED'
        out.append({'product_sku':p['product_sku'],'status':status,'constraints':results})
    out.extend({'product_sku':s,'status':'UNKNOWN','reason':'UNMAPPED_PRODUCT'} for s in data['unmapped_product_skus'])
    return {'size':size,'products':out}

def search_manufacturer_knowledge(text, product_skus=None, top_k=5):
    if not isinstance(text,str) or not text.strip() or len(text)>4000: raise ValueError('Query must contain 1–4000 characters')
    if type(top_k) is not int or not 1<=top_k<=20: raise ValueError('top_k must be 1–20')
    skus=strings(product_skus,'product_skus') if product_skus is not None else None
    from openai import OpenAI
    vec=OpenAI().embeddings.create(model=MODEL,dimensions=1536,input=[text]).data[0].embedding
    if len(vec)!=1536 or not all(math.isfinite(x) for x in vec): raise ValueError('Invalid embedding')
    vector='['+','.join(map(str,vec))+']'
    # Group authorized associations before limiting: shared chunks do not crowd out results.
    sql='''SELECT chunk_id,document_id,filename,page_number,section_type,content_format,retrieval_text,array_agg(product_sku ORDER BY product_sku) AS product_skus,1-(embedding <=> %s::vector) AS similarity FROM knowledge.runtime_chunks WHERE domain='MANUFACTURER' AND embedding_model=%s'''
    params=[vector,MODEL]
    if skus is not None: sql+=' AND product_sku=ANY(%s)'; params.append(skus)
    sql+=' GROUP BY chunk_id,document_id,filename,page_number,section_type,content_format,retrieval_text,embedding ORDER BY similarity DESC,chunk_id LIMIT %s'; params.append(top_k)
    return {'query':text,'results':query(sql,tuple(params)),'source_type':'MANUFACTURER','guidance':'Manufacturer statements are not independently verified; preserve attribution and qualifiers.'}
