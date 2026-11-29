import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('new_batches', Path(__file__).resolve().parents[1] / 'scripts/prepare-podcast-new-batches.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class PreparationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repos = [Path(self.tmp.name) / name for name in ('one', 'two')]
        self.source = 'learning-paths/a/b/01-test.json'
        self.script = 'podcast-scripts/a/01-test.json'
        lesson = {'key': 'test', 'title': {'de': 'Test'}, 'screens': [{'key': 'one', 'title': {'de': 'one'}}]}
        script = {'pathFile': '01-test.json', 'title': 'Test', 'coverage': {'screens': ['one'], 'cloze': ['x'], 'compare': 'x', 'reflect': 'x'},
                  'turns': ['Eins zwei drei vier fünf sechs sieben acht neun.'] * 20, 'thinkingAfter': [3, 10]}
        registry = {'language': 'de', 'bestOf': 8, 'paths': [{'id': 'a/b/test', 'source': self.source, 'plannedScript': self.script}]}
        for repo in self.repos:
            for path, value in [(self.source, lesson), (self.script, script), ('docs/podcast-rollout-de.json', registry)]:
                dest = repo / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(json.dumps(value))
        self.choice = {'id': 'a/b/test', 'reviewed': True, 'reviewerId': 'editor',
                       'sourceSha256': module.sha((self.repos[0] / self.source).read_bytes()),
                       'scriptSha256': module.sha((self.repos[0] / self.script).read_bytes())}
        self.artifact_path = Path(self.tmp.name) / 'review.json'
        self.artifact = {'version': 1, 'id': self.choice['id'], 'source': self.source, 'script': self.script,
                         'sourceSha256': self.choice['sourceSha256'], 'scriptSha256': self.choice['scriptSha256'],
                         'authorId': 'author', 'reviewerId': 'editor', 'independentReview': True, 'approved': True,
                         'checks': {k: True for k in ('facts', 'exerciseCoverage', 'safety', 'numbers', 'negation')}}
        self.artifact_path.write_text(json.dumps(self.artifact)); self.artifact_path.chmod(0o600)
        self.choice.update(reviewArtifact=str(self.artifact_path), reviewArtifactSha256=module.sha(self.artifact_path.read_bytes()))
        self.selection = {'language': 'de', 'bestOf': 8, 'requested': 1, 'paths': [self.choice]}
        self.gate = lambda: {'gateOpen': True, 'publicCataloguesVerified': True}

    def tearDown(self):
        self.tmp.cleanup()

    def test_prepares_without_writing(self):
        result = module.prepare(self.selection, self.repos, self.gate)
        self.assertEqual(result['batches'][0]['episode']['options']['best_of'], 8)
        self.assertEqual(len(result['batches'][0]['episode']['turns']), 22)
        self.assertEqual(result['batches'][0]['reviewArtifactSha256'], self.choice['reviewArtifactSha256'])

    def test_review_artifact_is_required_and_bound(self):
        del self.choice['reviewArtifact']
        with self.assertRaises(ValueError): module.prepare(self.selection, self.repos, self.gate)
        self.choice['reviewArtifact'] = str(self.artifact_path)
        self.artifact_path.write_text(json.dumps({**self.artifact, 'reviewerId': 'someone else'}))
        with self.assertRaisesRegex(ValueError, 'artifact hash'): module.prepare(self.selection, self.repos, self.gate)
        self.choice['reviewArtifactSha256'] = module.sha(self.artifact_path.read_bytes())
        with self.assertRaisesRegex(ValueError, 'reviewer differs'): module.prepare(self.selection, self.repos, self.gate)

    def test_review_must_be_private(self):
        self.artifact_path.chmod(0o644)
        with self.assertRaisesRegex(ValueError, 'private file'): module.prepare(self.selection, self.repos, self.gate)

    def test_gate_closed_fails(self):
        with self.assertRaises(ValueError):
            module.prepare(self.selection, self.repos, lambda: {'gateOpen': False})

    def test_review_hash_and_identity_required(self):
        self.choice['reviewerId'] = ''
        with self.assertRaises(ValueError): module.prepare(self.selection, self.repos, self.gate)
        self.choice['reviewerId'] = 'editor'
        self.choice['scriptSha256'] = '0' * 64
        with self.assertRaises(ValueError): module.prepare(self.selection, self.repos, self.gate)

    def test_repository_mismatch_and_duplicate_selection(self):
        (self.repos[1] / self.script).write_text('{}')
        with self.assertRaises(ValueError): module.prepare(self.selection, self.repos, self.gate)
        (self.repos[1] / self.script).write_bytes((self.repos[0] / self.script).read_bytes())
        self.selection.update(paths=[self.choice, self.choice], requested=2)
        with self.assertRaises(ValueError): module.prepare(self.selection, self.repos, self.gate)

    def test_missing_screen_and_unsafe_source(self):
        for repo in self.repos:
            path = repo / self.script
            data = json.loads(path.read_text()); data['coverage']['screens'] = []
            path.write_text(json.dumps(data))
        self.choice['scriptSha256'] = module.sha((self.repos[0] / self.script).read_bytes())
        with self.assertRaises(ValueError): module.prepare(self.selection, self.repos, self.gate)
        with self.assertRaises(ValueError): module.checked_path(self.repos[0], 'learning-paths/../../outside', 'learning-paths')

    def test_registry_script_transition_and_duplicate_id(self):
        for repo in self.repos:
            path = repo / 'docs/podcast-rollout-de.json'; data = json.loads(path.read_text())
            data['paths'][0]['script'] = None; path.write_text(json.dumps(data))
        _, original = module.registry_entry(self.repos, 'a/b/test')
        path = self.repos[1] / 'docs/podcast-rollout-de.json'; data = json.loads(path.read_text())
        data['paths'][0]['script'] = self.script; data['paths'][0]['status'] = 'script-ready'; path.write_text(json.dumps(data))
        self.assertEqual(original, module.registry_entry(self.repos, 'a/b/test')[1])
        data['paths'][0]['script'] = 'podcast-scripts/a/foreign.json'; path.write_text(json.dumps(data))
        with self.assertRaises(ValueError): module.registry_entry(self.repos, 'a/b/test')
        data['paths'][0]['script'] = self.script; data['paths'].append(dict(data['paths'][0])); path.write_text(json.dumps(data))
        with self.assertRaises(ValueError): module.registry_entry(self.repos, 'a/b/test')


if __name__ == '__main__': unittest.main()
