"""The one editorial ASR exception must not hide numbers or negations."""
import importlib.util
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
spec = importlib.util.spec_from_file_location('scoped_452', Path(__file__).resolve().parents[1] / 'scripts/resolve-podcast-scoped-452.py')
scoped = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scoped)


def words(text):
    return [{'word': word, 'start': i * .3, 'end': i * .3 + .2} for i, word in enumerate(text.split())]


class Scoped452Test(unittest.TestCase):
    def test_exact_single_variant_only(self):
        expected = 'Eine Ziffer darf nicht am Anfang stehen.'
        self.assertTrue(scoped.exact_after_one_variant(expected, words('Eine Ziffer darf nicht am Anfang stienen.'), 'stienen', 'stehen'))
        self.assertFalse(scoped.exact_after_one_variant(expected, words('Eine Ziffer darf am Anfang stienen.'), 'stienen', 'stehen'))
        self.assertFalse(scoped.exact_after_one_variant(expected, words('Zwei Ziffern dürfen nicht am Anfang stienen.'), 'stienen', 'stehen'))


if __name__ == '__main__':
    unittest.main()
