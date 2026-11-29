"""The pinned historical-name spelling cannot waive numbers or other words."""
import importlib.util
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
spec = importlib.util.spec_from_file_location('scoped903', Path(__file__).resolve().parents[1] / 'scripts/resolve-podcast-scoped-903.py')
scoped = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scoped)


def words(text):
    return [{'word': word, 'start': i * .3, 'end': i * .3 + .2} for i, word in enumerate(text.split())]


class Scoped903Test(unittest.TestCase):
    def test_name_spelling_keeps_numbers_and_negation(self):
        expected = 'Caesar-Verschlüsselung verschiebt nicht um drei.'
        self.assertTrue(scoped.r.strict_match(expected, scoped.normalized(words('Cesar-Verschlüsselung verschiebt nicht um 3.'))))
        self.assertFalse(scoped.r.strict_match(expected, scoped.normalized(words('Cesar-Verschlüsselung verschiebt nicht um 2.'))))
        self.assertFalse(scoped.r.strict_match(expected, scoped.normalized(words('Cesar-Verschlüsselung verschiebt um 3.'))))
        with self.assertRaises(ValueError):
            scoped.normalized(words('Cesarwort'))


if __name__ == '__main__':
    unittest.main()
