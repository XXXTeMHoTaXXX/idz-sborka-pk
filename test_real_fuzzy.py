import unittest,json
from domain import ROOT,PARTS,load_catalog
from real_fuzzy import calculate
class RealTests(unittest.TestCase):
 def setUp(self):
  ex=json.loads((ROOT/'data/real_price_example.json').read_text(encoding='utf-8'));self.s={k:v for k,v in ex['facts'].items() if k in PARTS}
 def test_example(self):
  r=calculate(self.s,150000,historical=True)
  self.assertEqual(r['source_values']['required_power_w'],435);self.assertEqual(r['inputs']['performance'],75);self.assertAlmostEqual(r['inputs']['upgrade'],49.4252873563)
 def test_budget(self):
  a=calculate(self.s,150000,historical=True);b=calculate(self.s,100000,historical=True)
  self.assertLess(b['inputs']['budget'],a['inputs']['budget'])
 def test_task(self):
  a=calculate(self.s,150000,'Офис и учёба',True);b=calculate(self.s,150000,'Игры Quad HD',True)
  self.assertGreater(a['inputs']['performance'],b['inputs']['performance'])
 def test_bad_socket(self):
  self.s['плата']=next(v['model'] for v in load_catalog()['плата'] if v['сокет']=='AM5')
  with self.assertRaises(ValueError):calculate(self.s,150000,historical=True)
 def test_incomplete(self):
  del self.s['озу']
  with self.assertRaises(ValueError):calculate(self.s,150000,historical=True)
if __name__=='__main__':unittest.main(verbosity=2)
