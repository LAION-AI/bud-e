import importlib.util
import sys
import unittest
from pathlib import Path

scripts = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(scripts))
spec = importlib.util.spec_from_file_location('splice1094', scripts/'splice-podcast-1094-once.py')
splice = importlib.util.module_from_spec(spec); spec.loader.exec_module(splice)


class SpliceTest(unittest.TestCase):
    def words(self, *tokens):
        return [{'word': w, 'start': i, 'end': i + .5} for i, w in enumerate(tokens)]

    def test_specific_thousand_fragment_and_name(self):
        text = 'Einfaches Bubble Sort benötigt ungefähr fünfhunderttausend Vergleiche.'
        self.assertTrue(splice.exact(text, self.words('Einfaches', 'Bubblesort', 'benötigt', 'ungefähr', '500', '.000', 'Vergleiche.')))
        self.assertFalse(splice.exact(text, self.words('Einfaches', 'Bubblesort', 'benötigt', 'ungefähr', '500', 'Vergleiche.')))
        self.assertFalse(splice.exact(text, self.words('Einfaches', 'Bubblesort', 'benötigt', 'nicht', 'ungefähr', '500', '.000', 'Vergleiche.')))
        self.assertFalse(splice.exact(text, self.words('Einfaches', 'Bubblesort', 'benötigt', 'ungefähr', '500', '.000', 'Vergleiche.', 'Vergleiche.')))

    def test_no_generic_endings(self):
        text = 'Eine schlechte Aufteilung kann es ebenfalls langsam machen.'
        self.assertFalse(splice.exact(text, self.words('Eine', 'schlechte', 'Aufteilung', 'kann', 'es', 'ebenfalls', 'langsam', 'mach.')))


if __name__ == '__main__': unittest.main()
