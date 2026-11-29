"""The pinned decimal normalization cannot waive numbers or punctuation rules."""
import importlib.util
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
spec = importlib.util.spec_from_file_location('scoped450', Path(__file__).resolve().parents[1] / 'scripts/resolve-podcast-scoped-450.py')
scoped = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scoped)


def words(text):
    return [{'word': word, 'start': i * .3, 'end': i * .3 + .2} for i, word in enumerate(text.split())]


class Scoped450Test(unittest.TestCase):
    def test_only_exact_decimal_and_pronoun(self):
        expected = 'Du schreibst du eins Punkt fünf mit Punkt, nicht mit Komma.'
        self.assertTrue(scoped.r.strict_match(expected, scoped.normalized(words('Du schreibst 1.5 mit Punkt, nicht mit Komma.'))))
        self.assertTrue(scoped.r.strict_match(expected, scoped.normalized(words('Du schreibst du 1 .5 mit Punkt, nicht mit Komma.'))))
        self.assertFalse(scoped.r.strict_match(expected, scoped.normalized(words('Du schreibst 3.1 mit Punkt, nicht mit Komma.'))))
        self.assertFalse(scoped.r.strict_match(expected, scoped.normalized(words('Du schreibst 33 mit Punkt, nicht mit Komma.'))))
        self.assertFalse(scoped.r.strict_match(expected, scoped.normalized(words('Du schreibst 1.5 mit Punkt, mit Komma.'))))
        self.assertFalse(scoped.r.strict_match(expected, scoped.normalized(words('Du schreibst 1.5 mit Komma, nicht mit Punkt.'))))
        tailed = scoped.normalized(words('Du schreibst 1.5 mit Punkt, nicht mit Komma. Zusatz'))
        check = scoped.r.cleanup.transcript_check(expected, tailed)
        self.assertGreater(len(tailed), check['anchor']['index'] + 1)
        with self.assertRaises(ValueError):
            scoped.normalized(words('1.5 1.5'))


if __name__ == '__main__':
    unittest.main()
