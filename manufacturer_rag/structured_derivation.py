"""Positive-only draft derivation; absence never implies false."""
def derive(code, assessments, materials):
    taxonomy={x['code']:x for x in materials['materials']}
    if code=='certified_organic_materials':
        out=[]
        for a in assessments:
            if a['attribute_code']!='certifications' or a['status']!='KNOWN': continue
            for v in a['values']:
                if v['status']=='KNOWN' and v['value'] in {'GOTS','GOLS'} and v['relationship']=='MATERIAL' and v['component'] and any('organic' in e['quote'].lower() and v['component'].lower() in e['quote'].lower() for e in v['evidence']):
                    out.append({'status':'KNOWN','value':{'material':v['component'],'certification':v['value']},'approval_status':'PENDING_REVIEW','phase':'DERIVED','dependency_value_ids':[v['value_id']],'evidence':v['evidence']})
        return out
    out=[]
    for a in assessments:
        if a['status']!='KNOWN' or a['attribute_code'] not in {'comfort_layer_materials','support_core_materials','cover_quilting_materials'}: continue
        for v in a['values']:
            if v['status']!='KNOWN': continue
            t=taxonomy[v['value']]
            match={'contains_latex':t['family']=='LATEX','contains_memory_foam':t['code']=='MEMORY_FOAM','contains_natural_materials':t['natural'] is True or (t['code']=='LATEX' and v.get('material_subtype')=='NATURAL')}[code]
            if match: out.append(v)
    if not out: return []
    return [{'status':'KNOWN','value':True,'approval_status':'PENDING_REVIEW','phase':'DERIVED','dependency_value_ids':[v['value_id'] for v in out],'evidence':[e for v in out for e in v['evidence']]}]
