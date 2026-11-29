import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest

scripts = Path(__file__).resolve().parents[1] / 'scripts'
spec = importlib.util.spec_from_file_location('proposal', scripts / 'propose-new-lesson-fleet-order.py')
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


class ProposalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.repos = [root / 'r1', root / 'r2']
        source, script = 'learning-paths/a/b/01-test.json', 'podcast-scripts/a/01-test.json'
        lesson = {'key': 'test', 'title': {'de': 'Test'}, 'screens': [{'title': {'de': 'one'}}]}
        authored = {'pathFile': '01-test.json', 'title': 'Test', 'coverage': {'screens': ['one'], 'cloze': ['x'], 'compare': 'x', 'reflect': 'x'},
                    'turns': ['Eins zwei drei vier fünf sechs sieben acht neun.'] * 20, 'thinkingAfter': [3, 10]}
        registry = {'language': 'de', 'bestOf': 8, 'paths': [{'id': 'a/b/test', 'source': source, 'script': script}]}
        for repo in self.repos:
            for name, data in ((source, lesson), (script, authored), ('docs/podcast-rollout-de.json', registry)):
                path = repo / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(json.dumps(data))
        source_hash = bridge.sha(self.repos[0] / source); script_hash = bridge.sha(self.repos[0] / script)
        artifact = root / 'editorial.json'
        artifact.write_text(json.dumps({'version': 1, 'id': 'a/b/test', 'source': source, 'script': script,
            'sourceSha256': source_hash, 'scriptSha256': script_hash, 'authorId': 'author', 'reviewerId': 'reviewer',
            'independentReview': True, 'approved': True, 'checks': dict.fromkeys(('facts', 'exerciseCoverage', 'safety', 'numbers', 'negation'), True)}))
        artifact.chmod(0o600)
        choice = {'id': 'a/b/test', 'reviewed': True, 'reviewerId': 'reviewer', 'sourceSha256': source_hash, 'scriptSha256': script_hash,
                  'reviewArtifact': str(artifact), 'reviewArtifactSha256': bridge.sha(artifact)}
        self.gate = {'gateOpen': True, 'publicCataloguesVerified': True}
        built = bridge.prepare.prepare({'language': 'de', 'bestOf': 8, 'requested': 1, 'paths': [choice]}, self.repos, lambda: self.gate)
        prepared = root / 'prepared'; prepared.mkdir(mode=0o700)
        self.folder = prepared / 'batch-0001'; self.folder.mkdir(mode=0o700)
        row = built['batches'][0]
        for key in ('episode', 'mapping'):
            path = self.folder / (key + '.json'); path.write_text(json.dumps(row.pop(key))); path.chmod(0o600)
        row['batchFolder'] = str(self.folder); row['episodeSha256'] = bridge.sha(self.folder / 'episode.json')
        self.prep = prepared / 'preparation.json'; self.prep.write_text(json.dumps(built)); self.prep.chmod(0o600)
        self.work = root / 'fleet'; (self.work / 'state').mkdir(parents=True); (self.work / 'tasks').mkdir()
        self.order = {'version': 1, 'language': 'de', 'bestOf': 8, 'servers': [
            {'id': 'new', 'base': 'https://example.com', 'initialWeight': 1},
            {'id': 'old', 'base': 'https://example.org', 'initialWeight': 1}], 'tasks': []}
        self.write_order(); (self.work / 'state/submission.json').write_text('{}')

    def tearDown(self): self.tmp.cleanup()
    def write_order(self): (self.work / 'order.json').write_text(json.dumps(self.order))
    def propose(self): return bridge.proposal(self.prep, self.work, self.repos, self.gate)

    def test_valid_and_no_order_secrets(self):
        result = self.propose()
        self.assertEqual(result['tasks'][0]['kind'], 'lesson')
        self.assertFalse(result['applied'])
        self.assertNotIn('example.com', json.dumps(result))

    def test_gate_and_mutations_fail(self):
        self.gate['gateOpen'] = False
        with self.assertRaises(ValueError): self.propose()
        self.gate['gateOpen'] = True
        (self.folder / 'episode.json').write_text('{}')
        with self.assertRaises(ValueError): self.propose()

    def test_unrelated_registry_churn_is_not_a_dependency(self):
        for index, repo in enumerate(self.repos):
            path = repo / 'docs/podcast-rollout-de.json'; data = json.loads(path.read_text())
            data['counts'] = {'published': index + 90}
            data['paths'].append({'id': 'another/lesson/x', 'source': 'different', 'status': 'published' if index else 'needs-script'})
            data['paths'][0]['status'] = 'script-ready' if index else 'needs-script'
            path.write_text(json.dumps(data))
        self.assertEqual(len(self.propose()['tasks']), 1)

    def test_legacy_without_entry_pin_remains_fail_closed(self):
        data = json.loads(self.prep.read_text()); data['batches'][0].pop('registryEntrySha256')
        self.prep.write_text(json.dumps(data))
        self.assertEqual(len(self.propose()['tasks']), 1)
        for repo in self.repos:
            path = repo / 'docs/podcast-rollout-de.json'; registry = json.loads(path.read_text())
            registry['counts'] = {'published': 99}; path.write_text(json.dumps(registry))
        with self.assertRaisesRegex(ValueError, 'Registry changed'): self.propose()

    def test_selected_entry_mutation_is_rejected(self):
        for field, bad in [('source', 'learning-paths/a/b/foreign.json'), ('script', 'podcast-scripts/a/foreign.json'),
                           ('title', 'Attacker title'), ('number', 22), ('extraField', 'unexpected')]:
            original = []
            for repo in self.repos:
                p = repo / 'docs/podcast-rollout-de.json'; original.append(p.read_bytes())
                data = json.loads(p.read_text()); data['paths'][0][field] = bad; p.write_text(json.dumps(data))
            with self.subTest(field=field), self.assertRaises(ValueError): self.propose()
            for repo, data in zip(self.repos, original): (repo / 'docs/podcast-rollout-de.json').write_bytes(data)

    def test_selected_entry_difference_between_repos_rejected(self):
        p = self.repos[1] / 'docs/podcast-rollout-de.json'
        data = json.loads(p.read_text()); data['paths'][0]['scope'] = 'different'; p.write_text(json.dumps(data))
        with self.assertRaises(ValueError): self.propose()

    def test_duplicate_order_episode_and_ledger(self):
        task = self.propose()['tasks'][0]
        self.order['tasks'] = [dict(task, id='other', batchFolder='/elsewhere')]; self.write_order()
        with self.assertRaises(ValueError): self.propose()
        self.order['tasks'] = []; self.write_order()
        ledger = self.work / 'tasks/old-task'; ledger.mkdir()
        (ledger / 'receipt.local.json').write_text(json.dumps({'digest': task['episodeSha256'], 'secret': 'never-output'}))
        with self.assertRaises(ValueError): self.propose()

    def test_review_uses_fleet_task_materialization(self):
        review_spec = importlib.util.spec_from_file_location('lesson_review_test', scripts / 'review-new-lesson-fleet.py')
        import sys
        sys.path.insert(0, str(scripts))
        review = importlib.util.module_from_spec(review_spec); review_spec.loader.exec_module(review)
        episode_path = self.folder / 'episode.json'
        episode = json.loads(episode_path.read_text())
        timeline = [{'turn': i, 'text': t['text'], 'start_s': float(i * 2), 'end_s': float(i * 2 + 1)}
                    for i, t in enumerate(episode['turns']) if t['type'] == 'speech']
        (self.folder / 'report.json').write_text(json.dumps({'job': {'state': 'completed'}, 'script': episode, 'timeline': timeline}))
        (self.folder / 'original.mp3').write_bytes(b'synthetic audio')
        task = self.work / 'tasks' / 'synthetic'; task.mkdir()
        manifest = task / 'materialized.json'
        manifest.write_text(json.dumps({'audioSha256': bridge.sha(self.folder / 'original.mp3'),
                                        'reportSha256': bridge.sha(self.folder / 'report.json')}))
        binding = {'episodeSha256': bridge.sha(episode_path), 'mappingSha256': bridge.sha(self.folder / 'mapping.json'),
                   'materializedSha256': bridge.sha(manifest), 'materializedPath': str(manifest),
                   'preparationSha256': bridge.sha(self.prep)}
        self.assertEqual(review.validate(self.folder, binding, self.repos)[0], episode)
        manifest.write_text('{}')
        with self.assertRaises(ValueError): review.validate(self.folder, binding, self.repos)


if __name__ == '__main__': unittest.main()
