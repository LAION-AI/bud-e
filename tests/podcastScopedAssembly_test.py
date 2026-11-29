"""Case-bound ASR spelling decisions must preserve negations and numbers."""
import importlib.util
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
spec = importlib.util.spec_from_file_location('scoped_assembly', Path(__file__).resolve().parents[1] / 'scripts/resolve-podcast-scoped-assembly.py')
scoped = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scoped)


def words(text):
    return [{'word': word, 'start': i * .3, 'end': i * .3 + .2} for i, word in enumerate(text.split())]


class ScopedAssemblyTest(unittest.TestCase):
    def test_variants_do_not_waive_other_words(self):
        expected = 'Tor leitet nicht drei Wege weiter.'
        variants = {'thor': 'Tor'}
        self.assertTrue(scoped.exact_with_variants(expected, words('Thor leitet nicht drei Wege weiter.'), variants))
        self.assertFalse(scoped.exact_with_variants(expected, words('Thor leitet drei Wege weiter.'), variants))
        self.assertFalse(scoped.exact_with_variants(expected, words('Thor leitet nicht zwei Wege weiter.'), variants))
        self.assertFalse(scoped.exact_with_variants(expected, words('Thor leitet nicht drei Wege weiter. Zusatz'), variants))

    def test_source_wave_variant_does_not_waive_negation(self):
        expected = 'Die Lichtquelle leuchtet nicht allein.'
        variants = {'lichtwelle': 'Lichtquelle'}
        self.assertTrue(scoped.exact_with_variants(expected, words('Die Lichtwelle leuchtet nicht allein.'), variants))
        self.assertFalse(scoped.exact_with_variants(expected, words('Die Lichtwelle leuchtet allein.'), variants))
        self.assertFalse(scoped.exact_with_variants(expected, words('Die Lichtwelle leuchtet nicht immer allein.'), variants))

    def test_pretraining_inflection_keeps_zero_and_negation(self):
        expected = 'Große Modelle starten nicht immer bei null.'
        variants = {'groß': 'Große'}
        self.assertTrue(scoped.exact_with_variants(expected, words('Groß Modelle starten nicht immer bei 0.'), variants))
        self.assertFalse(scoped.exact_with_variants(expected, words('Groß Modelle starten immer bei 0.'), variants))
        self.assertFalse(scoped.exact_with_variants(expected, words('Groß Modelle starten nicht immer bei 1.'), variants))


if __name__ == '__main__':
    unittest.main()
