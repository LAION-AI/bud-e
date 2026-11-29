"""The one missing-noun decision never changes numbers or negations."""
import importlib.util
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
spec = importlib.util.spec_from_file_location('scoped931', Path(__file__).resolve().parents[1] / 'scripts/resolve-podcast-scoped-931.py')
scoped = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scoped)


def words(text):
    return [{'word': word, 'start': i * .3, 'end': i * .3 + .2} for i, word in enumerate(text.split())]


class Scoped931Test(unittest.TestCase):
    def test_exact_context_and_numbers(self):
        expected = 'Daraus entstehen die öffentlichen Werte acht und neunzehn. Nicht zwei.'
        exact = 'Daraus entstehen die öffentliche 8 und 19. Nicht 2.'
        self.assertTrue(scoped.review.strict_match(expected, scoped.corrected_words(words(exact))))
        self.assertFalse(scoped.review.strict_match(expected, scoped.corrected_words(words(exact.replace('Nicht 2', 'Nicht 3')))))
        self.assertFalse(scoped.review.strict_match(expected, scoped.corrected_words(words(exact.replace('Nicht ', '')))))
        with self.assertRaises(ValueError):
            scoped.corrected_words(words(exact.replace('19.', '18.')))


if __name__ == '__main__':
    unittest.main()
