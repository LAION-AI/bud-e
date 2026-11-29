import importlib.util
import sys
import unittest
from pathlib import Path

scripts=Path(__file__).resolve().parents[1]/'scripts';sys.path.insert(0,str(scripts))
spec=importlib.util.spec_from_file_location('window870',scripts/'resolve-podcast-870-window-overlap.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class TestWindow(unittest.TestCase):
    def windows(self):
        return [{'offsetSeconds':0,'tokens':[' Einzelheiten',' kennen'], 'timestamps':[27.1,27.7],'logprobs':[0,0],'text':'Einzelheiten kennen'},
                {'offsetSeconds':27,'tokens':[' Einzelheiten',' kennen'],'timestamps':[.15,.75],'logprobs':[0,0],'text':'Einzelheiten kennen'}]
    def test_only_pinned_two_tokens_and_overlaps(self):
        windows=self.windows();words=module.r.cleanup.parakeet_words({'windows':windows})
        merged,derived=module.scoped_merge(windows,words)
        self.assertEqual(len(merged),2);self.assertEqual(derived[1]['tokens'],[])
        altered=self.windows();altered[1]['tokens'][1]=' anders'
        with self.assertRaises(ValueError):module.scoped_merge(altered,module.r.cleanup.parakeet_words({'windows':altered}))
        altered=self.windows();altered[1]['timestamps']=[.6,.95]
        with self.assertRaises(ValueError):module.scoped_merge(altered,module.r.cleanup.parakeet_words({'windows':altered}))


if __name__=='__main__':unittest.main()
