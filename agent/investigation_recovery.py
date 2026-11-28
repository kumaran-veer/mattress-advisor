"""Bounded recovery contracts and product-specific synthesis context."""
from decimal import Decimal

def recovery_options(obligations, gaps, tools):
    available=set(tools) if tools is not None else {'get_product_attributes','search_manufacturer_knowledge'}
    parents={p for p,items in obligations.items() if any(o['requires_followup'] for o in items)} | {p for p,g in gaps.items() if g['requires_followup']}
    return {'product_skus':sorted(parents),'tools':sorted(available & {'get_product_attributes','search_manufacturer_knowledge'})}

def recovery_schema(options):
    # JSON schema uses a uniform envelope; host validates tool-specific arguments.
    st={'type':'string'}
    props={'tool':{'type':'string','enum':options['tools']},'product_sku':{'type':'string','enum':options['product_skus']},'query':st,'attribute_codes':{'type':'array','items':st},'reason':st}
    return {'type':'object','properties':props,'required':list(props),'additionalProperties':False}

def recovery_action(action, options):
    if 'product_sku' in action and 'arguments' not in action:
        n=action.get('tool'); args={'product_skus':[action['product_sku']]}
        if n=='search_manufacturer_knowledge': args.update(query=action.get('query'),top_k=5)
        else:
            if action.get('attribute_codes'): args['attribute_codes']=action['attribute_codes']
        return {'tool':n,'arguments':args,'reason':action.get('reason','')}
    return action

def original_documents(record):
    content=record.get('content',{})
    ids=set()
    if content.get('document_id'): ids.add(content['document_id'])
    for attribute in content.get('attributes',{}).values():
        for value in attribute.get('values',[]):
            for evidence in value.get('evidence',[]):
                if evidence.get('document_id'): ids.add(evidence['document_id'])
    return sorted(ids)

def dossier(index, obligations, catalog, rows):
    out={}
    for r in rows:
        p=r.get('product_sku')
        if not p: continue
        sources=[{'ref':k,**v,'original_document_ids':original_documents(v)} for k,v in index.items() if p in v['product_skus'] and v['source_type']!='CATALOG']
        groups={}
        for source in sources:
            for doc in source['original_document_ids']:
                groups.setdefault(doc,[]).append(source['ref'])
        price=Decimal(str(r['candidate']['price']))
        comparisons=[{'sku':other['candidate']['sku'],'name':other['candidate'].get('name'),'incremental_cost':str(price-Decimal(str(other['candidate']['price'])))} for other in rows if other['category']=='TOP_MATCH' and Decimal(str(other['candidate']['price']))<price]
        out[p]={'catalog':catalog.get(str(r['candidate']['product_id']),{}),'preferences':obligations.get(p,[]),'sources':sources,'original_document_groups':groups,'cheaper_eligible_comparisons':comparisons}
    return out

def ranking_metadata(top):
    prices=[Decimal(str(r['candidate']['price'])) for r in top]
    return {r['candidate']['sku']:{'rank':i+1,'displayed':i<3,'lowest_price_among_top_matches':prices[i]==min(prices),'price_difference_to_next_rank':str(prices[i+1]-prices[i]) if i+1<len(prices) else None} for i,r in enumerate(top)}
