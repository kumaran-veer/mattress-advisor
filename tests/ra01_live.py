"""Run from project root: python -m tests.ra01_live (or python tests/ra01_live.py with PYTHONPATH=.)."""
import argparse,json
from dotenv import load_dotenv
from manufacturer_rag import runtime_retrieval as r

def main():
    p=argparse.ArgumentParser(); p.add_argument('--semantic',action='store_true'); args=p.parse_args(); load_dotenv()
    counts={}
    for name in ('runtime_attributes','runtime_assessments','runtime_chunks','chunk_embedding'):
        counts[name]=r.query('SELECT count(*) AS n FROM knowledge.'+name)[0]['n']
    assert counts==dict(runtime_attributes=421,runtime_assessments=330,runtime_chunks=130,chunk_embedding=121),counts
    assert r.query('SELECT release_id FROM knowledge.knowledge_release')==[{'release_id':'manufacturer-v2'}]
    assert r.query('SELECT count(*) AS n FROM knowledge.chunk_embedding JOIN knowledge.knowledge_chunk USING(chunk_id) WHERE restricted')[0]['n']==0
    skus=['02540M','02541M','02542M','02543M']
    for size,n in [('TWIN',910),('TWIN_XL',1139),('FULL',1290),('QUEEN',1518),('KING',1928)]:
        d=r.get_product_attributes(skus,['coil_count'],size)
        assert len(d['products'])==4
        for x in d['products']:
            assert any(v['value_number']==n and v['evidence'] for v in x['attributes']['coil_count']['values']),x
    result=r.filter_products([{'attribute_code':'coil_count','value':1518,'unit':'count'}],skus+['__missing__'],'QUEEN')
    assert all(x['status']=='SATISFIED' for x in result['products'][:4]),result
    assert result['products'][-1]['status']=='UNKNOWN'
    if args.semantic:
        for q in ['coil count and support','nombre de ressorts et soutien']:
            result=r.search_manufacturer_knowledge(q,['02541M'],5)
            assert result['results'] and all(x['product_skus']==['02541M'] for x in result['results']),result
    print(json.dumps({'status':'PASSED','counts':counts,'coil_pairs_verified':20,'semantic_executed':args.semantic},indent=2))
if __name__=='__main__': main()
