"""Offline regression of semantic preparation, approval and publication planning."""
import json
from pathlib import Path
from . import publication_readiness as readiness, knowledge_approval as approval, load_knowledge as loader

def replay(root=Path('.')):
    m=root/'manifests'
    read=lambda p:json.loads(p.read_text())
    paths=[m/'approved_corpus_v4.json',m/'document_representation_v4_integrated_b.json',m/'source_chunks_exp_2c4.json',root/'manufacturer_evidence_exceptions_exp_2c4.json',m/'structured_attributes_final_h37.json',root/'manufacturer_segmentation_review_exp_2c4.json']
    inputs=list(map(read,paths))
    draft,report,worksheet=readiness.run(*inputs)
    if draft!=read(m/'manufacturer_knowledge_draft_v1.json'): raise ValueError('Draft regression')
    result=approval.run(draft,read(m/'manufacturer_knowledge_decisions_v1.json'),report,inputs[4])
    expected=[m/'manufacturer_knowledge_approved_v1.json',m/'structured_attributes_approved_v1.json',m/'manufacturer_knowledge_decisions_v1.json',root/'manufacturer_approval_report_v1.json']
    if any(x!=read(p) for x,p in zip(result,expected)): raise ValueError('Approval regression')
    rows,texts,_,counts=loader.prepare({k:(root/f if k=='report' else m/f) for k,f in loader.NAMES.items()})
    if len(texts)!=101 or counts['approved_values']!=304 or counts['approved_associations']!=110: raise ValueError('Publication regression')
    return {'status':'PASSED','counts':counts,'tables':{k:len(v) for k,v in rows.items()},'llm_calls':0,'database_writes':0}

if __name__=='__main__': print(json.dumps(replay(),indent=2))
