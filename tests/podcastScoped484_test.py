"""The pinned homophone does not normalize numbers or negations."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
spec = importlib.util.spec_from_file_location('scoped484', Path(__file__).resolve().parents[1] / 'scripts/resolve-podcast-scoped-484.py')
scoped = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scoped)


def words(text):
    return [{'word': word, 'start': i * .3, 'end': i * .3 + .2} for i, word in enumerate(text.split())]


class Scoped484Test(unittest.TestCase):
    def test_only_homophone_is_changed(self):
        expected = 'Vier Leerzeichen sind nicht bloß Schmuck.'
        self.assertTrue(scoped.r.strict_match(expected, scoped.normalized(words('Vier Lehrzeichen sind nicht bloß Schmuck.'))))
        self.assertFalse(scoped.r.strict_match(expected, scoped.normalized(words('Drei Lehrzeichen sind nicht bloß Schmuck.'))))
        self.assertFalse(scoped.r.strict_match(expected, scoped.normalized(words('Vier Lehrzeichen sind bloß Schmuck.'))))
        with self.assertRaises(ValueError):
            scoped.normalized(words('Lehrzeichen Lehrzeichen'))

    def test_tail_and_source_pin_are_independent_gates(self):
        expected = 'Vier Leerzeichen sind nicht bloß Schmuck.'
        recognized = scoped.normalized(words('Vier Lehrzeichen sind nicht bloß Schmuck. Zusatz'))
        check = scoped.r.cleanup.transcript_check(expected, recognized)
        self.assertTrue(scoped.r.strict_match(expected, recognized))
        self.assertGreater(len(recognized), check['anchor']['index'] + 1)
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'source.wav'
            source.write_bytes(b'original')
            pins = {source: scoped.r.digest(source)}
            scoped.check_pins(pins)
            source.write_bytes(b'changed')
            with self.assertRaises(ValueError):
                scoped.check_pins(pins)


if __name__ == '__main__':
    unittest.main()
