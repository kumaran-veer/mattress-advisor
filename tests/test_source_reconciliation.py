import unittest
from manufacturer_rag.source_reconciliation import compact
class Tests(unittest.TestCase):
    def test_decimal(self): self.assertNotEqual(compact('25\n.'),compact('2.5'))
    def test_ligature(self): self.assertEqual(compact('ﬁrm'),compact('firm'))
    def test_repetition(self): self.assertNotEqual(compact('foam\nfoam'),compact('foam'))
    def test_fraction(self): self.assertNotEqual(compact('3/4'),compact('34'))
