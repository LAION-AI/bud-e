import importlib.util
import sys
import unittest
from pathlib import Path

scripts=Path(__file__).resolve().parents[1]/'scripts';sys.path.insert(0,str(scripts))
spec=importlib.util.spec_from_file_location('disjoint1104',scripts/'resolve-podcast-1104-disjoint-asr.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class TestDisjoint(unittest.TestCase):
    def test_sample_exact_complete_cover(self):
        original=bytes(range(40));left,right=module.split_pcm(original,9)
        self.assertEqual(len(left),18);self.assertEqual(left+right,original)
        for frame in (-1,0,20,21,True):
            with self.assertRaises(ValueError):module.split_pcm(original,frame)
        with self.assertRaises(ValueError):module.split_pcm(b'abc',1)


if __name__=='__main__':unittest.main()
