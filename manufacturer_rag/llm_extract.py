"""Optional LLM-assisted attribute proposals. Never automatically publishes claims.

Outputs proposed claims with page-local exact quotes for human review. For image-heavy
pages, reviewer should inspect the PDF image; extracted text can be incomplete.
"""
import json
from openai import OpenAI


def propose_attributes(section: dict, model: str = 'gpt-4.1-mini') -> dict:
    content=section['content']
    response=OpenAI().chat.completions.create(
        model=model, temperature=0,
        response_format={'type':'json_object'},
        messages=[
            {'role':'system','content':('Extract only manufacturer specifications explicitly present in the supplied page. '
                'Return JSON object {"attributes":[{"name":"...","value":"...","size":null or "Queen",'
                '"evidence_quote":"exact short contiguous source text","claim_type":"TECHNICAL_SPECIFICATION|MANUFACTURER_BENEFIT_CLAIM|HEALTH_RELATED_CLAIM"}]}. '
                'Do not infer sizes, performance, or medical benefits. Return empty attributes if uncertain.')},
            {'role':'user','content':f"Model: {section.get('model_key')}\nPage: {section['page_number']}\nText:\n{content}"}
        ])
    data=json.loads(response.choices[0].message.content)
    proposals=[]
    for a in data.get('attributes',[]):
        quote=a.get('evidence_quote','')
        if not isinstance(quote,str) or not quote.strip() or quote not in content:
            continue
        if a.get('claim_type') not in ('TECHNICAL_SPECIFICATION','MANUFACTURER_BENEFIT_CLAIM','HEALTH_RELATED_CLAIM'):
            continue
        proposals.append({**a,'model_key':section.get('model_key'), 'source_page':section['page_number'], 'review_status':'PENDING_HUMAN_REVIEW'})
    return {'attributes':proposals}
