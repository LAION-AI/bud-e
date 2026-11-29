"""One pinned homophone never waives thresholds, negations or tail text."""
import importlib.util
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
spec = importlib.util.spec_from_file_location('scoped1013', Path(__file__).resolve().parents[1] / 'scripts/resolve-podcast-scoped-1013.py')
scoped = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scoped)


def words(text):
    return [{'word': word, 'start': i * .3, 'end': i * .3 + .2} for i, word in enumerate(text.split())]


class Scoped1013Test(unittest.TestCase):
    def test_only_spelling_changes(self):
        expected = 'Bei drei Anteilen braucht das Polynom mehr Koeffizienten.'
        self.assertTrue(scoped.r.strict_match(expected, scoped.normalized(words('Bei drei Anteilen braucht das Polinom mehr Koeffizienten.'))))
        self.assertFalse(scoped.r.strict_match(expected, scoped.normalized(words('Bei zwei Anteilen braucht das Polinom mehr Koeffizienten.'))))
        self.assertFalse(scoped.r.strict_match(expected, scoped.normalized(words('Bei drei Anteilen braucht das Polinom nicht mehr Koeffizienten.'))))
        tail_words = scoped.normalized(words('Bei drei Anteilen braucht das Polinom mehr Koeffizienten. Zusatz'))
        match = scoped.r.cleanup.transcript_check(expected, tail_words)
        self.assertLess(match['anchor']['index'] + 1, len(tail_words))
        with self.assertRaises(ValueError):
            scoped.normalized(words('Polinom Polinom'))


if __name__ == '__main__':
    unittest.main()
