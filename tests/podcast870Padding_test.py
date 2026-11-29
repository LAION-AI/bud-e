import importlib.util
import sys
import unittest
from pathlib import Path

scripts=Path(__file__).resolve().parents[1]/'scripts';sys.path.insert(0,str(scripts))
spec=importlib.util.spec_from_file_location('padding870',scripts/'resolve-podcast-870-padding.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class TestPadding(unittest.TestCase):
    def words(self,*tokens):return [{'word':w,'start':i,'end':i+.5} for i,w in enumerate(tokens)]
    def test_missing_heisst_cannot_pass(self):
        text='Diese Idee heißt Polymorphie, also Vielgestaltigkeit.'
        self.assertFalse(module.exact(text,self.words('Diese','Idee','Polymorphie,','also','Vielgestaltigkeit.')))
        self.assertTrue(module.exact(text,self.words('Diese','Idee','heißt','Polymorphie,','also','Vielgestaltigkeit.')))
    def test_name_is_scoped(self):
        words=self.words('von','Gustav,','Ida','und','Bertha.')
        self.assertEqual(module.normalized(words)[-1]['word'],'Berta.')
        with self.assertRaises(ValueError):module.normalized(self.words('über','Bertha.'))
        with self.assertRaises(ValueError):module.normalized(self.words('von','Gustav','Ida','und','Bertha','Bertha'))


if __name__=='__main__':unittest.main()
