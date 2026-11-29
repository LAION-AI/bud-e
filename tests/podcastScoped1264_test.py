"""The two pinned spelling/inflection variants never waive germination needs."""
import importlib.util
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
spec = importlib.util.spec_from_file_location('scoped1264', Path(__file__).resolve().parents[1] / 'scripts/resolve-podcast-scoped-1264.py')
scoped = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scoped)


def words(text):
    return [{'word': word, 'start': i * .3, 'end': i * .3 + .2} for i, word in enumerate(text.split())]


class Scoped1264Test(unittest.TestCase):
    def test_ingredients_and_polarity_remain_strict(self):
        expected = 'Der Bohnensamen braucht Wasser, Sauerstoff und passende Wärme.'
        variants = {'bonensamen': 'Bohnensamen', 'passen': 'passende'}
        self.assertTrue(scoped.r.strict_match(expected, scoped.normalized(words('Der Bonensamen braucht Wasser, Sauerstoff und passen Wärme.'), variants)))
        self.assertFalse(scoped.r.strict_match(expected, scoped.normalized(words('Der Bonensamen braucht ohne Wasser, Sauerstoff und passen Wärme.'), variants)))
        self.assertFalse(scoped.r.strict_match(expected, scoped.normalized(words('Der Bonensamen braucht Wasser und passen Wärme.'), variants)))
        with self.assertRaises(ValueError):
            scoped.normalized(words('passen passen'), variants)


if __name__ == '__main__':
    unittest.main()
