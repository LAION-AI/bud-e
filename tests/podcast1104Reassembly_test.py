import importlib.util
import sys
import unittest
from pathlib import Path

scripts=Path(__file__).resolve().parents[1]/'scripts';sys.path.insert(0,str(scripts))
spec=importlib.util.spec_from_file_location('reassembly1104',scripts/'resolve-podcast-1104-reassembly.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class Test1104(unittest.TestCase):
    def words(self,*tokens):return [{'word':w,'start':i,'end':i+.5} for i,w in enumerate(tokens)]
    def test_single_isolated_context(self):
        words=self.words('als','die','Rechnungen','unseres','Lernmodells.')
        self.assertEqual(module.normalized_isolated(words)[2]['word'],'Rechnung')
        self.assertEqual(words[2]['word'],'Rechnungen')
        with self.assertRaises(ValueError):module.normalized_isolated(self.words('andere','Rechnungen','unseres','Lernmodells.'))
        with self.assertRaises(ValueError):module.normalized_isolated(self.words('als','die','Rechnungen','unseres','Lernmodells.','Rechnungen'))
    def test_full_audio_has_no_inflection_waiver(self):
        text='Die Rechnung unseres Lernmodells ist deutlich einfacher.'
        self.assertFalse(module.base.exact(text,self.words('Die','Rechnungen','unseres','Lernmodells','sind','deutlich','einfacher.')))


if __name__=='__main__':unittest.main()
