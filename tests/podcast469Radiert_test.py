import importlib.util
import sys
import unittest
from pathlib import Path

scripts=Path(__file__).resolve().parents[1]/'scripts'; sys.path.insert(0,str(scripts))
spec=importlib.util.spec_from_file_location('radiert469',scripts/'resolve-podcast-469-radiert.py')
module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)


class Test469(unittest.TestCase):
    def words(self,*tokens): return [{'word':w,'start':i,'end':i+.5} for i,w in enumerate(tokens)]
    def test_only_exact_context(self):
        words=self.words('wird','mit','sich','selbst','radiert.')
        self.assertEqual(module.normalize(words)[-1]['word'],'addiert.')
        self.assertEqual(words[-1]['word'],'radiert.')
        with self.assertRaises(ValueError): module.normalize(self.words('nicht','selbst','radiert.'))
        with self.assertRaises(ValueError): module.normalize(self.words('mit','sich','selbst','radiert.','radiert.'))
    def test_protected_content_and_tail(self):
        text='Welche Informationen brauchst du für dreiunddreißig und sechs?'
        self.assertFalse(module.exact(text,self.words('Welche','Informationen','brauchst','du','für','dreiunddreißig','und','sieben?')))
        self.assertFalse(module.exact(text,self.words('Welche','Informationen','brauchst','du','für','dreiunddreißig','und','sechs?','sechs?')))


if __name__=='__main__': unittest.main()
