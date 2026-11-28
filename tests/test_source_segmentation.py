import unittest
from manufacturer_rag.source_segmentation import split,HEADINGS,cell,digest,run
class Tests(unittest.TestCase):
 def test_preserve(self):
  t='FABRIC/QUILT\n• Foam\n• Foam\nCOMFORT LAYERS\nLatex'; self.assertEqual(''.join(t[a:b] for a,b,_,_ in split(t,HEADINGS)),t)
 def test_decimal(self): self.assertNotEqual(cell('25\n.'),cell('2.5'))
 def test_numbered(self):
  t='QUILTING\n1 Foam\n2 Foam'; self.assertEqual(len(list(split(t,HEADINGS))),1)
 def test_hash(self): self.assertEqual(digest({'a':1,'b':2}),digest({'b':2,'a':1}))
 def test_lineage(self):
  with self.assertRaises(ValueError): run({}, {}, {})
