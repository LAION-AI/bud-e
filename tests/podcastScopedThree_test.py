"""Context-pinned corrections must not hide number or negation changes."""
import importlib.util
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
spec = importlib.util.spec_from_file_location('scopedthree', Path(__file__).resolve().parents[1] / 'scripts/resolve-podcast-scoped-three.py')
scoped = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scoped)


def words(text):
    return [{'word': word, 'start': i * .3, 'end': i * .3 + .2} for i, word in enumerate(text.split())]


class ScopedThreeTest(unittest.TestCase):
    def test_exact_context_does_not_hide_protected_differences(self):
        expected = 'Fünf verschiedene Fragen sind nicht einfach.'
        case = scoped.CASES[635]
        self.assertTrue(scoped.r.strict_match(expected, scoped.normalized(words('Fünf verschieden Fragen sind nicht einfach.'), case)))
        self.assertFalse(scoped.r.strict_match(expected, scoped.normalized(words('Vier verschieden Fragen sind nicht einfach.'), case)))
        self.assertFalse(scoped.r.strict_match(expected, scoped.normalized(words('Fünf verschieden Fragen sind einfach.'), case)))
        with self.assertRaises(ValueError):
            scoped.normalized(words('verschieden Fragen verschieden Fragen'), case)


if __name__ == '__main__':
    unittest.main()
