import unittest
from manufacturer_rag.h32 import equivalent,merge

def v(i,phase='PROJECTION',desc='foam',role='BASE_MATERIAL',size=None):
 return dict(value='FOAM',material_role=role,material_subtype='UNKNOWN',applicability='MODEL_WIDE',size=size,relationship='',phase=phase,source_description=desc,evidence=[{'id':i,'quote':desc}],chunk_ids=[i],value_id=i)
class Tests(unittest.TestCase):
 def test_cross_phase(self): self.assertTrue(equivalent(v('a'),v('b','TARGETED')))
 def test_same_phase_distinct(self): self.assertFalse(equivalent(v('a'),v('b')))
 def test_role(self): self.assertFalse(equivalent(v('a'),v('a',role='INFUSION')))
 def test_size(self): self.assertFalse(equivalent(v('a'),v('a',size='KING')))
 def test_description(self): self.assertFalse(equivalent(v('a'),v('b','TARGETED','other foam')))
 def test_shared_evidence(self): self.assertTrue(equivalent(v('a'),v('a',desc='other foam')))
 def test_merge(self):
  a,b=v('a'),v('b','TARGETED');merge(a,b);self.assertEqual(len(a['evidence']),2);self.assertEqual(a['reconciled_candidates'],[b]);self.assertEqual(a['chunk_ids'],['a','b'])
