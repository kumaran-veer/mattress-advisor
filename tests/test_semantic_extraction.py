import unittest
from manufacturer_rag.semantic_extraction import validate,table_pairs
class SemanticTests(unittest.TestCase):
    def test_table(self):
        b=dict(kind='VISUAL_TABLE',data=dict(rows=[['Queen','King'],['850','1088']]))
        # two-column horizontal tables are ambiguous and deliberately not inferred
        b['data']['rows']=[['Twin','Queen','King'],['512','850','1088']]
        self.assertIn(('QUEEN',850),table_pairs(b))
        u=dict(topic='coil count',attribute='COIL_COUNT',claim_type='TECHNICAL_SPECIFICATION',size='QUEEN',statement='Queen has 850 coils',evidence_ids=['a'])
        self.assertEqual(validate(u,{'a':b}),[])
        u['statement']='Queen has 1088 coils'; self.assertIn('TABLE_SIZE_VALUE_MISMATCH',validate(u,{'a':b}))
        u['evidence_ids']=['other']; self.assertIn('UNKNOWN_OR_CROSS_PAGE_EVIDENCE',validate(u,{'a':b}))
    def test_vertical(self):
        self.assertEqual(table_pairs(dict(data=dict(rows=[['Double','704'],['Twin XL','544']]))),[('FULL',704),('TWIN_XL',544)])
