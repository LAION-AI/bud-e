"""Assembly recovery never waives failed source-clip checks."""
import importlib.util
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
spec = importlib.util.spec_from_file_location('assembly_repair', Path(__file__).resolve().parents[1] / 'scripts/repair-fleet-assembly.py')
repair = importlib.util.module_from_spec(spec)
spec.loader.exec_module(repair)


class AssemblyRepairTest(unittest.TestCase):
    def test_only_assembly_failures_are_eligible(self):
        with self.assertRaises(ValueError):
            repair.checked_parts(Path('/unused/results.json'), {'passed': False, 'reasons': ['turn 1: independent ASR mismatch']})
        with self.assertRaises(ValueError):
            repair.checked_parts(Path('/unused/results.json'), {'passed': True, 'reasons': []})


if __name__ == '__main__':
    unittest.main()
