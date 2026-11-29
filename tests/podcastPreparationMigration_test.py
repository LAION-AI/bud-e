import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('migration', Path(__file__).resolve().parents[1] / 'scripts/migrate-podcast-preparation-entry-pins.py')
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)


class PreparationMigrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.repos = [self.root / 'one', self.root / 'two']
        rows, choices = [], []
        for i in range(4):
            key = f'lesson-{i}'; source = f'learning-paths/a/b/{i}.json'; script = f'podcast-scripts/a/{i}.json'
            lesson = {'key': key, 'title': {'de': key}, 'screens': [{'title': {'de': 'screen'}}]}
            authored = {'pathFile': f'{i}.json', 'title': key, 'coverage': {'screens': ['screen'], 'cloze': ['x'], 'compare': 'x', 'reflect': 'x'},
                        'turns': ['Eins zwei drei vier fünf sechs sieben acht neun.'] * 20, 'thinkingAfter': [3, 10]}
            rows.append({'id': 'a/b/' + key, 'source': source, 'script': script, 'status': 'script-ready'})
            for repo in self.repos:
                for name, value in ((source, lesson), (script, authored)):
                    p = repo / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(json.dumps(value))
            sh = m.sha((self.repos[0] / source).read_bytes()); th = m.sha((self.repos[0] / script).read_bytes())
            review = self.root / f'review-{i}.json'
            review.write_text(json.dumps({'version': 1, 'id': 'a/b/' + key, 'source': source, 'script': script, 'sourceSha256': sh, 'scriptSha256': th,
                'authorId': 'author', 'reviewerId': 'reviewer', 'approved': True, 'independentReview': True,
                'checks': dict.fromkeys(('facts', 'exerciseCoverage', 'safety', 'numbers', 'negation'), True)})); review.chmod(0o600)
            choices.append({'id': 'a/b/' + key, 'sourceSha256': sh, 'scriptSha256': th, 'reviewed': True, 'reviewerId': 'reviewer',
                            'reviewArtifact': str(review), 'reviewArtifactSha256': m.sha(review.read_bytes())})
        for repo in self.repos:
            p = repo / 'docs/podcast-rollout-de.json'; p.parent.mkdir(parents=True); p.write_text(json.dumps({'language': 'de', 'bestOf': 8, 'paths': rows}))
        self.selection = self.root / 'selection.json'; self.selection.write_text(json.dumps({'language': 'de', 'bestOf': 8, 'requested': 4, 'paths': choices})); self.selection.chmod(0o600)
        gate = {'gateOpen': True, 'publicCataloguesVerified': True}
        built = m.prepare.prepare(json.loads(self.selection.read_text()), self.repos, lambda: gate)
        self.folder = self.root / 'prepared'; self.folder.mkdir(mode=0o700)
        evidence, tasks = [], []
        for i, row in enumerate(built['batches']):
            folder = self.folder / f'batch-{i}'; folder.mkdir(mode=0o700)
            episode, mapping = row.pop('episode'), row.pop('mapping')
            for name, obj in (('episode', episode), ('mapping', mapping)):
                path = folder / (name + '.json'); path.write_text(json.dumps(obj)); path.chmod(0o600)
            row.pop('registryEntrySha256'); row['batchFolder'] = str(folder); row['episodeSha256'] = m.sha((folder / 'episode.json').read_bytes())
            task_id = 'lesson-' + m.sha(row['id'].encode())
            tasks.append({'id': task_id, 'kind': 'lesson', 'batchFolder': str(folder), 'episodeSha256': row['episodeSha256']})
            evidence.append({'id': task_id, 'lessonId': row['id'], 'mappingSha256': m.sha((folder / 'mapping.json').read_bytes()),
                             'sourceSha256': mapping[0]['sourceSha256'], 'scriptSha256': mapping[0]['scriptSha256'], 'reviewArtifactSha256': row['reviewArtifactSha256']})
        self.prep = self.folder / 'preparation.json'; self.prep.write_text(json.dumps(built)); self.prep.chmod(0o600)
        self.old = self.prep.read_bytes(); self.old_sha = m.sha(self.old)
        self.proposal = self.root / 'proposal.json'; self.proposal.write_text(json.dumps({'schema': 'new-lesson-fleet-patch-proposal-v1',
            'preparationSha256': self.old_sha, 'tasks': tasks, 'evidence': evidence})); self.proposal.chmod(0o600)
        self.backup = self.root / 'backup.json'
        self.selection_sha = m.sha(self.selection.read_bytes()); self.proposal_sha = m.sha(self.proposal.read_bytes())

    def tearDown(self): self.tmp.cleanup()

    def run_migration(self):
        return m.migrate(self.prep, self.selection, self.proposal, self.old_sha, self.selection_sha, self.proposal_sha, self.backup, self.repos)

    def test_migration_is_exact_and_idempotent(self):
        mapping_before = [(self.folder / f'batch-{i}/mapping.json').read_bytes() for i in range(4)]
        self.assertEqual(self.run_migration()['status'], 'migrated')
        self.assertEqual(self.backup.read_bytes(), self.old)
        self.assertEqual(len([x for x in json.loads(self.prep.read_text())['batches'] if x.get('registryEntrySha256')]), 4)
        self.assertEqual(self.run_migration()['status'], 'already-migrated')
        self.assertEqual(mapping_before, [(self.folder / f'batch-{i}/mapping.json').read_bytes() for i in range(4)])

    def test_registry_mapping_script_and_preparation_tampering_fail(self):
        paths = [self.repos[1] / 'docs/podcast-rollout-de.json', self.folder / 'batch-0/mapping.json',
                 self.repos[0] / 'podcast-scripts/a/0.json', self.prep, self.proposal]
        for path in paths:
            original = path.read_bytes(); path.write_bytes(original + b' ')
            with self.subTest(path=path), self.assertRaises(ValueError): self.run_migration()
            self.assertFalse(self.backup.exists()); path.write_bytes(original)

    def test_incorrect_prior_mapping_hash_and_existing_backup_fail(self):
        proposal = json.loads(self.proposal.read_text()); proposal['evidence'][0]['mappingSha256'] = '0' * 64
        self.proposal.write_text(json.dumps(proposal)); self.proposal_sha = m.sha(self.proposal.read_bytes())
        with self.assertRaisesRegex(ValueError, 'Mapping hash'): self.run_migration()
        self.assertFalse(self.backup.exists())

    def test_conflicting_backup_and_interrupted_retry(self):
        self.backup.write_bytes(b'foreign'); self.backup.chmod(0o600)
        with self.assertRaisesRegex(ValueError, 'backup differs'): self.run_migration()
        self.assertEqual(self.prep.read_bytes(), self.old)
        self.backup.write_bytes(self.old)
        self.assertEqual(self.run_migration()['status'], 'migrated')
        self.backup.write_bytes(b'changed')
        with self.assertRaises(ValueError): self.run_migration()

    def test_late_registry_change_is_rejected_without_replacement(self):
        original = m.rebuild; calls = 0
        def changing(*args, **kwargs):
            nonlocal calls
            calls += 1
            result = original(*args, **kwargs)
            if calls == 2:
                path = self.repos[1] / 'docs/podcast-rollout-de.json'
                path.write_bytes(path.read_bytes() + b' ')
            return result
        with patch.object(m, 'rebuild', side_effect=changing):
            with self.assertRaises(ValueError): self.run_migration()
        self.assertEqual(self.prep.read_bytes(), self.old)
        self.assertEqual(self.backup.read_bytes(), self.old)

    def test_prior_proposal_task_mutation_is_rejected(self):
        data = json.loads(self.proposal.read_text()); data['tasks'][0]['batchFolder'] = '/different'
        self.proposal.write_text(json.dumps(data)); self.proposal_sha = m.sha(self.proposal.read_bytes())
        with self.assertRaisesRegex(ValueError, 'Prior proposal'): self.run_migration()


if __name__ == '__main__': unittest.main()
