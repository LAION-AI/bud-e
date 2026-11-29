"""The new operator-spelling proof cannot waive inclusive OR or quantities."""
import importlib.util
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
spec = importlib.util.spec_from_file_location('scoped492spelled', Path(__file__).resolve().parents[1] / 'scripts/resolve-podcast-scoped-492-spelled.py')
scoped = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scoped)


def words(text):
    return [{'word': word, 'start': i * .3, 'end': i * .3 + .2} for i, word in enumerate(text.split())]


class Scoped492SpelledTest(unittest.TestCase):
    def test_only_adjective_ending_changes(self):
        expected = 'Mindestens eine wahre Teilbedingung. Auch beide dürfen wahr sein.'
        self.assertTrue(scoped.r.strict_match(expected, scoped.normalized(words('Mindestens eine wah Teilbedingung. Auch beide dürfen wahr sein.'))))
        self.assertFalse(scoped.r.strict_match(expected, scoped.normalized(words('Mindestens zwei wah Teilbedingung. Auch beide dürfen wahr sein.'))))
        self.assertFalse(scoped.r.strict_match(expected, scoped.normalized(words('Mindestens eine wah Teilbedingung. Beide dürfen nicht wahr sein.'))))
        with self.assertRaises(ValueError):
            scoped.normalized(words('wah Teilbedingung wah Teilbedingung'))


if __name__ == '__main__':
    unittest.main()
