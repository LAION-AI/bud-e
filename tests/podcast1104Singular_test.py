import importlib.util
import sys
import unittest
from pathlib import Path

scripts=Path(__file__).resolve().parents[1]/'scripts';sys.path.insert(0,str(scripts))
spec=importlib.util.spec_from_file_location('singular1104',scripts/'resolve-podcast-1104-singular.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class TestSingular(unittest.TestCase):
    def test_single_exact_subtoken_context(self):
        tokens=[' als',' die',' Re','ch','n','ungen',' unser','es',' L','ern','mod','ell','s']
        windows=[{'offsetSeconds':0},{'offsetSeconds':4.71,'tokens':tokens,'text':'Rechnungen unseres Lernmodells','logprobs':[0]*len(tokens)}]
        result=module.normalized(windows)
        self.assertEqual(result[1]['tokens'][5],'ung');self.assertEqual(windows[1]['tokens'][5],'ungen')
        self.assertIsNone(result[1]['logprobs'][5])
        bad=[windows[0],dict(windows[1],offsetSeconds=4.72)]
        with self.assertRaises(ValueError):module.normalized(bad)
        bad=[windows[0],dict(windows[1],tokens=tokens+tokens)]
        with self.assertRaises(ValueError):module.normalized(bad)


if __name__=='__main__':unittest.main()
