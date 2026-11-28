import unittest
from manufacturer_rag.h36b import mapping_ok,coil_scope,require
class Tests(unittest.TestCase):
    def candidate(self,q,**kw): return dict(evidence=[dict(quote=q)],**kw)
    def test_edge_positive(self): self.assertTrue(mapping_ok('edge_support_construction','FOAM_ENCASEMENT',self.candidate('Foam encased with firm foam for edge support')))
    def test_edge_negative(self): self.assertFalse(mapping_ok('edge_support_construction','FOAM_ENCASEMENT',self.candidate('Foam encased coil system')))
    def test_foundation(self): self.assertFalse(mapping_ok('foundation_requirements','PLATFORM',self.candidate('Compatible with platform bases',relationship='REQUIRED')))
    def test_polyethylene(self): self.assertTrue(mapping_ok('cover_quilting_materials','POLYETHYLENE',self.candidate('19% Polyethylene knit cover')))
    def test_micro(self): self.assertEqual(coil_scope(self.candidate('Total micro coil count: King 2,400',relationship='TOTAL',component=''))['relationship'],'UNSPECIFIED')
    def test_perimeter(self): self.assertEqual(coil_scope(self.candidate('Perimeter coil count: King 1,315',relationship='PERIMETER',component=''))['relationship'],'PERIMETER')
    def test_require(self):
        with self.assertRaises(ValueError): require(False,'bad')
