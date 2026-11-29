import importlib.util
import sys
import unittest
from pathlib import Path

scripts=Path(__file__).resolve().parents[1]/'scripts';sys.path.insert(0,str(scripts))
spec=importlib.util.spec_from_file_location('reassembly870',scripts/'resolve-podcast-870-reassembly.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class TestReassembly(unittest.TestCase):
    def words(self,*tokens):return [{'word':w,'start':i,'end':i+.5} for i,w in enumerate(tokens)]
    def test_only_isolated_heisst_omission(self):
        text='Diese Idee heißt Polymorphie, also Vielgestaltigkeit.'
        self.assertTrue(module.first_turn_exception(text,self.words('Diese','Idee','Polymorphie,','also','Vielgestaltigkeit.')))
        self.assertFalse(module.first_turn_exception(text,self.words('Diese','Idee','Polymorphie,','also','Viergestaltigkeit.')))
        self.assertFalse(module.first_turn_exception(text,self.words('Diese','Idee','Polymorphie,','also','Vielgestaltigkeit.','Vielgestaltigkeit.')))
        self.assertFalse(module.base.exact(text,self.words('Diese','Idee','Polymorphie,','also','Vielgestaltigkeit.')))


if __name__=='__main__':unittest.main()
