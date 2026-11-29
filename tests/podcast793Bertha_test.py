import importlib.util
import sys
import unittest
from pathlib import Path

scripts = Path(__file__).resolve().parents[1]/'scripts'
sys.path.insert(0,str(scripts))
spec=importlib.util.spec_from_file_location('bertha793',scripts/'resolve-podcast-793-bertha.py')
module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)


class TestBertha(unittest.TestCase):
    def words(self,*tokens): return [{'word':w,'start':i,'end':i+.5} for i,w in enumerate(tokens)]
    def test_exact_context_only(self):
        words = self.words('Wörter','Bertha,','Ida,','Anton','und','Sonne.')
        self.assertEqual(module.normalize_whisper(words)[1]['word'],'Berta,')
        self.assertEqual(words[1]['word'],'Bertha,')
        with self.assertRaises(ValueError): module.normalize_whisper(self.words('Wörter','Bertha,','Ida,','Anton','und','Sonne.','Bertha'))
        with self.assertRaises(ValueError): module.normalize_whisper(self.words('über','Bertha','statt','Sonne'))
    def test_missing_negation_or_tail_not_waived(self):
        expected='Betroffene sollten nicht bloß eine unverständliche Zahl bekommen.'
        self.assertFalse(module.exact(expected,self.words('Betroffene','sollten','bloß','eine','unverständliche','Zahl','bekommen.')))
        self.assertFalse(module.exact(expected,self.words('Betroffene','sollten','nicht','bloß','eine','unverständliche','Zahl','bekommen.','bekommen.')))


if __name__=='__main__': unittest.main()
