import unittest
from manufacturer_rag.h31 import table_pairs, table_count_supported, candidates, source_text
class Tests(unittest.TestCase):
 def setUp(self):
  self.b={'kind':'PDF_TABLE_CANDIDATE','data':{'rows':[['TWIN','TWINXL','DOUBLE','QUEEN','KING'],['910','1139','1290','1518','1928']]},'_coil_table':True}
  self.c={'relationship':'TOTAL','raw_value':'1518','size':'QUEEN','evidence':[{'id':'b','quote':source_text(self.b)}]}
 def test_pairs(self): self.assertEqual(table_pairs(self.b),{'TWIN':910,'TWIN_XL':1139,'FULL':1290,'QUEEN':1518,'KING':1928})
 def test_valid(self): self.assertTrue(table_count_supported(self.c,{'b':self.b}))
 def test_wrong_count(self): self.c['raw_value']='1928'; self.assertFalse(table_count_supported(self.c,{'b':self.b}))
 def test_wrong_scope(self): self.c['relationship']='PERIMETER'; self.assertFalse(table_count_supported(self.c,{'b':self.b}))
 def test_unclassified_table(self): self.b['_coil_table']=False; self.assertFalse(table_count_supported(self.c,{'b':self.b}))
 def test_quote(self): self.c['evidence'][0]['quote']='QUEEN 1518'; self.assertFalse(table_count_supported(self.c,{'b':self.b}))
 def test_ragged(self): self.b['data']['rows'][1].pop(); self.assertEqual(table_pairs(self.b),{})
 def test_duplicate_size(self): self.b['data']['rows'][0][0]='KING'; self.assertEqual(table_pairs(self.b),{})
 def test_latex(self):
  q='Natural Latex Infused HR2 Gel Foam'; m={'materials':[{'code':x,'aliases':[x.replace('_',' ')]} for x in ['NATURAL_LATEX','LATEX','GEL','FOAM']]}; c={'raw_value':q,'evidence':[{'quote':q}]}; vals=candidates({'code':'comfort_layer_materials'},c,m,False); self.assertIn(('natural latex','LATEX','INFUSION','NATURAL'),vals); self.assertIn(('gel','GEL','CONSTITUENT','UNKNOWN'),vals)
if __name__=='__main__': unittest.main()
