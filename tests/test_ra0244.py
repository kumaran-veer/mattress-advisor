import unittest,json,copy
from pathlib import Path
from agent.recommendation_agent import assessment_errors, alternative_errors, merge_correction
from agent.evidence_registry import registry, coverage, clean
F=json.loads(Path(__file__).with_name('ra0243_replay.json').read_text())
class EvidenceReplay(unittest.TestCase):
    def test_replay(self):
        a,changes=clean(F['initial'],F['request'],F['rows'],alternative_errors)
        self.assertFalse(assessment_errors(a,F['rows'],F['request'],F['evidence']))
        a=merge_correction(a,F['corrected'],['ranked_skus incomplete'],F['rows'])
        a,more=clean(a,F['request'],F['rows'],alternative_errors)
        self.assertFalse(alternative_errors(a,F['rows'],F['request']))
        self.assertEqual(a['ranked_skus'],F['corrected']['ranked_skus'])
        self.assertEqual(a['assessments']['3-02542M'],F['initial']['assessments']['3-02542M'])
        self.assertTrue(changes)
    def test_cross_product(self):
        a,_=clean(F['corrected'],F['request'],F['rows'],alternative_errors)
        a['assessments']['3-02542M'][0]['evidence_refs']=a['assessments']['3-02541M'][0]['evidence_refs']
        self.assertTrue(any('3-02542M: invalid evidence' in e for e in assessment_errors(a,F['rows'],F['request'],F['evidence'])))
    def test_coverage(self):
        c=coverage(F['evidence'],F['rows'],F['trace']); self.assertEqual(sum(bool(v['semantic_chunks']) for v in c.values()),3); self.assertEqual(len(c),10)
        self.assertIn('search_manufacturer_knowledge',c['52532M']['attempted_tools']); self.assertEqual(c['52532M']['semantic_chunks'],0)
