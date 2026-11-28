import copy,json,unittest
from pathlib import Path
from manufacturer_rag.release_replay import replay
from manufacturer_rag.knowledge_approval import run
from manufacturer_rag.publication_readiness import run as prepare
class ReleaseReplay(unittest.TestCase):
    def test_replay(self): self.assertEqual(replay()['status'],'PASSED')
    def test_approval_guards(self):
        read=lambda p:json.loads(Path(p).read_text())
        m=Path('manifests'); s=read(m/'structured_attributes_final_h37.json')
        d,r,w=prepare(read(m/'approved_corpus_v4.json'),read(m/'document_representation_v4_integrated_b.json'),read(m/'source_chunks_exp_2c4.json'),read('manufacturer_evidence_exceptions_exp_2c4.json'),s,read('manufacturer_segmentation_review_exp_2c4.json'))
        with self.assertRaises(ValueError): run(d,w,r,s)
        approved=read(m/'manufacturer_knowledge_decisions_v1.json')
        for key,val in [('decision','PENDING_REVIEW'),('excluded_chunk_ids',['invalid']),('vendor','invalid')]:
            bad=copy.deepcopy(approved); bad['groups'][0][key]=val
            with self.assertRaises(ValueError): run(d,bad,r,s)
        bad=copy.deepcopy(d);bad['chunks'][0]['source_content']='changed'
        with self.assertRaises(ValueError): run(bad,approved,r,s)
if __name__=='__main__':unittest.main()
