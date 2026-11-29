"""The one omitted-pronoun decision cannot waive changed meaning."""
import importlib.util
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
spec = importlib.util.spec_from_file_location('scoped797', Path(__file__).resolve().parents[1] / 'scripts/resolve-podcast-scoped-797-assembly.py')
scoped = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scoped)


def words(text):
    return [{'word': word, 'start': i * .3, 'end': i * .3 + .2} for i, word in enumerate(text.split())]


class Scoped797Test(unittest.TestCase):
    def test_only_one_missing_pronoun(self):
        expected = 'Du kannst du fragen, ob nicht drei Menschen helfen.'
        recognized = words('Du kannst fragen, ob nicht drei Menschen helfen.')
        self.assertTrue(scoped.review.strict_match(expected, scoped.insert_du(recognized)))
        self.assertFalse(scoped.review.strict_match(expected, scoped.insert_du(words('Du kannst fragen, ob drei Menschen helfen.'))))
        self.assertFalse(scoped.review.strict_match(expected, scoped.insert_du(words('Du kannst fragen, ob nicht zwei Menschen helfen.'))))
        with self.assertRaises(ValueError):
            scoped.insert_du(words('Du kannst du fragen.'))


if __name__ == '__main__':
    unittest.main()
