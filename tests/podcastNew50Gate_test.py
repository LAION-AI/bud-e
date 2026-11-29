"""The phase boundary fails closed on partial or inconsistent publication."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('new50gate', Path(__file__).resolve().parents[1] / 'scripts/podcast-new50-phase-gate.py')
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class New50GateTest(unittest.TestCase):
    def test_all_fifty_must_match_in_both_repositories(self):
        with tempfile.TemporaryDirectory() as folder:
            repos = [Path(folder) / 'one', Path(folder) / 'two']
            rows = [{'id': f's/m/{i}', 'source': f'learning-paths/{i}.json'} for i in range(50)]
            manifest = {'language': 'de', 'requested': 50, 'paths': rows}
            podcast = {'language': 'de', 'src': '/learning-audio/a.mp3'}
            for repo in repos:
                (repo / 'learning-paths').mkdir(parents=True)
                for row in rows:
                    (repo / row['source']).write_text(json.dumps({'podcast': podcast}))
            ready, missing = gate.local_gate(repos, manifest)
            self.assertEqual(len(ready), 50)
            self.assertEqual(missing, [])
            (repos[1] / rows[-1]['source']).write_text('{}')
            ready, missing = gate.local_gate(repos, manifest)
            self.assertEqual(len(ready), 49)
            self.assertEqual(missing, [rows[-1]['id']])
            duplicate = {**manifest, 'paths': rows[:-1] + [rows[0]]}
            with self.assertRaises(ValueError):
                gate.local_gate(repos, duplicate)

    def test_public_catalogue_must_match_without_warnings(self):
        podcast = {'language': 'de', 'src': '/learning-audio/a.mp3'}
        catalogue = {'errors': [], 'warnings': [], 'subjects': [{'key': 's', 'modules': [
            {'key': 'm', 'paths': [{'key': 'p', 'podcast': podcast}]}]}]}
        gate.live_gate({'s/m/p': podcast}, [catalogue, catalogue])
        with self.assertRaises(ValueError):
            gate.live_gate({'s/m/p': {**podcast, 'src': '/learning-audio/b.mp3'}}, [catalogue])
        with self.assertRaises(ValueError):
            gate.live_gate({'s/m/p': podcast}, [{**catalogue, 'warnings': ['warning']}])


if __name__ == '__main__':
    unittest.main()
