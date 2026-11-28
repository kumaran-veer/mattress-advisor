import unittest
from manufacturer_rag.runtime_retrieval import evaluate,size_code

def value(code=None,number=None,boolean=None,**kw):
    return dict(dict(value_id='v',value_code=code,value_number=number,value_boolean=boolean,applicability='MODEL_WIDE',size_code=None,unit_code=None),**kw)
def check(values,target,card='multiple',size=None,**kw):
    return evaluate({'values':values,'definition':{'cardinality':card}},dict(value=target,**kw),size)['status']
class RetrievalTests(unittest.TestCase):
    def test_positive(self): self.assertEqual(check([value('LATEX')],'LATEX'),'SATISFIED')
    def test_missing_material(self): self.assertEqual(check([value('FOAM')],'LATEX'),'UNKNOWN')
    def test_false(self): self.assertEqual(check([value(boolean=False)],True),'NOT_SATISFIED')
    def test_conflict(self): self.assertEqual(check([value(boolean=False),value(boolean=True)],True),'UNKNOWN')
    def test_scalar(self): self.assertEqual(check([value('SOFT')],'FIRM','single'),'NOT_SATISFIED')
    def test_size(self):
        v=value(number=1518,applicability='SIZE_SPECIFIC',size_code='QUEEN',unit_code='count')
        self.assertEqual(check([v],1500,size='QUEEN',op='gte',unit='count'),'SATISFIED')
        self.assertEqual(check([v],1500,size='KING',op='gte',unit='count'),'UNKNOWN')
        self.assertEqual(check([v],1500,op='gte',unit='count'),'UNKNOWN')
    def test_unit(self): self.assertEqual(check([value(number=120,unit_code='month')],10,unit='year'),'UNKNOWN')
    def test_relationship(self): self.assertEqual(check([value('ADJUSTABLE',relationship='COMPATIBLE')],'ADJUSTABLE',relationship='REQUIRED'),'UNKNOWN')
    def test_size_alias(self): self.assertEqual(size_code('Double'),'FULL')
    def test_unknown(self): self.assertEqual(check([],True),'UNKNOWN')
