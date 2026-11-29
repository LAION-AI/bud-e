import importlib.util
import unittest
import sys
from pathlib import Path

path = Path(__file__).resolve().parents[1] / 'scripts/review-new-lesson-fleet.py'
sys.path.insert(0, str(path.parent))
spec = importlib.util.spec_from_file_location('new_lesson_review', path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ReviewTest(unittest.TestCase):
    def test_exact_and_repetition(self):
        def words(*tokens):
            return [{'word': t, 'start': i, 'end': i + .5} for i, t in enumerate(tokens)]
        self.assertTrue(module.exact('Das ist nicht drei.', words('Das', 'ist', 'nicht', 'drei.')))
        self.assertFalse(module.exact('Das ist nicht drei.', words('Das', 'ist', 'drei.')))
        self.assertFalse(module.exact('Das ist nicht drei.', words('Das', 'ist', 'nicht', 'vier.')))
        self.assertFalse(module.exact('Das ist nicht drei.', words('Das', 'ist', 'nicht', 'drei.', 'drei.')))


if __name__ == '__main__':
    unittest.main()
