"""Prepare source-preserving semantic knowledge and joint publication worksheet offline."""
import argparse,json
from pathlib import Path
from collections import Counter
from .source_corpus import run as corpus
from .publication_readiness import run as readiness,digest,require

INPUTS=('approved.json','representation.json','representation_report.json','structured_finalized.json','structured_finalization_report.json','vocabulary_snapshot_reconciled_3b1.json')
OUTPUTS=('semantic_corpus.json','semantic_segmentation_report.json','semantic_evidence_exceptions.json','semantic_publication_draft.json','semantic_publication_report.json','publication_review.json')

def prepare(m,r,a,h,f,v):
    require(h.get('finalization_status')=='VALIDATED_DRAFT' and h.get('status')=='DRAFT','Structured draft not finalized')
    require(f.get('result_sha256')==digest(h) and h.get('finalization_manifest_sha256')==digest(m),'Structured lineage mismatch')
    require(h.get('approved_vocabulary_sha256')==f.get('approved_vocabulary_sha256')==digest(v),'Vocabulary lineage mismatch')
    require(h['source_sha256']['representation']==digest(r),'Structured representation mismatch')
    require(all(x['approval_status']=='PENDING_REVIEW' and all(y['approval_status']=='PENDING_REVIEW' for y in x['values']) for x in h['assessments']),'Premature structured approval')
    c,s,e=corpus(m,r,a)
    # Preserve source text; classify exact brand-only labels as metadata in readiness.
    d,p,w=readiness(m,r,c,e,h,s)
    p['formats']=dict(Counter(x['content_format'] for x in c['chunks']))
    p['representation_report_sha256']=digest(a)
    p['structured_finalization_report_sha256']=digest(f)
    p['vocabulary_snapshot_sha256']=digest(v)
    p['limitations']=['Unresolved evidence remains outside retrieval candidates; review before publication.','Source reconstruction is not independent PDF completeness verification.']
    return c,s,e,d,p,w

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run-dir',type=Path,required=True);a=p.parse_args()
    paths=[a.run_dir/n for n in OUTPUTS];require(not any(x.exists() for x in paths),'Output collision')
    result=prepare(*(json.loads((a.run_dir/n).read_text(encoding='utf-8')) for n in INPUTS))
    for path,obj in zip(paths,result):
        with path.open('x',encoding='utf-8') as f:json.dump(obj,f,ensure_ascii=False,indent=2);f.write('\n')
    print(json.dumps(result[4],indent=2))
if __name__=='__main__':main()
