import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'; sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('failed_task_recovery_test', SCRIPTS / 'recover-failed-podcast-tasks.py')
recovery = importlib.util.module_from_spec(spec); spec.loader.exec_module(recovery)


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.work = self.root / 'work'; self.work.mkdir(mode=0o700)
        self.output = self.root / 'recovery'; self.output.mkdir(mode=0o700)
        self.parent = self.root / 'source'; self.parent.mkdir(mode=0o700)
        self.batch = self.parent / 'batch'; self.batch.mkdir(mode=0o700)
        self.ident = recovery.ALLOWED[0]
        self.td = self.work / 'tasks' / self.ident; self.td.mkdir(parents=True, mode=0o700)
        self.save(self.parent / 'selection.json', {'turns': [{'turn': 5}]})
        self.save(self.batch / 'episode.json', {'language': 'de', 'turns': [{'text': 'Unverändert.'}]})
        self.save(self.batch / 'mapping.json', [{'sourceTurn': 5}])
        self.sha = self.digest(self.batch / 'episode.json')
        self.save(self.batch / 'provenance.json', {'reviewKind': 'lesson-turn-retake',
            'episodeSha256': self.sha, 'mappingSha256': self.digest(self.batch / 'mapping.json'),
            'selectionSha256': self.digest(self.parent / 'selection.json'), 'sourceTaskId': 'source-unchanged'})
        self.save(self.td / 'status.json', {'state': 'failed', 'last_error': recovery.STORAGE_ERROR})
        self.save(self.td / 'receipt.local.json', {'server': 'old', 'base': 'https://old.example',
            'digest': self.sha, 'job_token': 'never-emit-this-token'})
        self.order = {'version': 1, 'language': 'de', 'bestOf': 8,
            'servers': [{'id': name, 'base': 'https://' + name + '.example', 'initialWeight': 1} for name in ('old', 'new')],
            'tasks': [{'id': self.ident, 'kind': 'retake', 'reviewKind': 'lesson-turn-retake',
                       'episodeSha256': self.sha, 'batchFolder': str(self.batch)}]}
        self.save(self.work / 'order.json', self.order)
        self.private_patch = patch.object(recovery, 'PRIVATE', self.root); self.private_patch.start()
        self.no_api = patch.object(recovery.fleet, 'request', side_effect=AssertionError('API forbidden')); self.no_api.start()

    def tearDown(self):
        self.no_api.stop(); self.private_patch.stop(); self.temp.cleanup()

    @staticmethod
    def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()

    @staticmethod
    def save(path, value):
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2)); path.chmod(0o600)

    def run_recovery(self, apply=False): return recovery.recover(self.work, self.output, [self.ident], apply)

    def snapshot(self):
        return {str(p): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}

    def test_default_dry_run_has_zero_writes_and_no_token_output(self):
        before = self.snapshot(); result = self.run_recovery()
        self.assertTrue(result['dryRun']); self.assertEqual(before, self.snapshot())
        self.assertNotIn('never-emit-this-token', json.dumps(result))

    def test_apply_is_exact_append_preserves_all_old_evidence_and_is_idempotent(self):
        before = self.snapshot(); result = self.run_recovery(True); task = result['recoveries'][0]['task']
        after = json.loads((self.work / 'order.json').read_bytes())
        self.assertEqual(after, {**self.order, 'tasks': [*self.order['tasks'], task]})
        self.assertEqual(task['preferredServer'], 'new'); self.assertEqual(task['recoveryForTaskId'], self.ident)
        self.assertEqual(task['episodeSha256'], self.sha)
        for path, data in before.items():
            if path != str(self.work / 'order.json'): self.assertEqual(Path(path).read_bytes(), data)
        target = Path(task['batchFolder'])
        for name in recovery.FILES:
            self.assertEqual((target / name).read_bytes(), (self.batch / name).read_bytes())
            self.assertEqual((target / name).stat().st_mode & 0o777, 0o600)
        self.assertEqual((target.parent / 'selection.json').read_bytes(), (self.parent / 'selection.json').read_bytes())
        first = self.snapshot(); again = self.run_recovery(True)
        self.assertEqual(again['recoveries'][0]['phase'], 'already-queued'); self.assertEqual(first, self.snapshot())

    def test_rate_limited_running_and_unconfirmed_failures_are_rejected(self):
        for status in ({'state': 'failed', 'last_error': '429 rate limited'},
                       {'state': 'running', 'last_error': recovery.STORAGE_ERROR}, {'state': 'failed'}):
            self.save(self.td / 'status.json', status)
            with self.assertRaises(ValueError): self.run_recovery(True)
        self.assertEqual(json.loads((self.work / 'order.json').read_bytes()), self.order)

    def test_existing_output_at_either_location_is_rejected(self):
        for folder in (self.td, self.batch):
            for name in recovery.OUTPUTS:
                path = folder / name; path.write_bytes(b'existing'); path.chmod(0o600)
                with self.assertRaises(ValueError): self.run_recovery(True)
                path.unlink()

    def test_missing_or_changed_selection_and_changed_episode_are_rejected(self):
        self.save(self.parent / 'selection.json', {'turns': []})
        with self.assertRaisesRegex(ValueError, 'selection'): self.run_recovery(True)
        self.save(self.batch / 'episode.json', {'language': 'de', 'turns': []})
        with self.assertRaisesRegex(ValueError, 'hashes'): self.run_recovery(True)

    def test_unknown_task_and_another_recovery_are_rejected(self):
        with self.assertRaises(ValueError): recovery.recover(self.work, self.output, ['unrelated'], True)
        other = {**self.order['tasks'][0], 'id': 'different-recovery', 'batchFolder': str(self.root / 'other'),
                 'recoveryForTaskId': self.ident}
        self.order['tasks'].append(other); self.save(self.work / 'order.json', self.order)
        with self.assertRaises(ValueError): self.run_recovery(True)

    def test_binding_accepts_only_the_confirmed_byte_identical_recovery(self):
        self.run_recovery(True)
        rows = json.loads((self.work / 'order.json').read_bytes())['tasks']
        binding = recovery.queue.qa.binding
        binding.validate_episode_uniqueness(self.work, rows)
        for field, value in [('id', 'forged'), ('recoveryForTaskId', 'other'), ('preferredServer', 'old')]:
            altered = [rows[0], {**rows[1], field: value}]
            with self.subTest(field=field), self.assertRaises(ValueError):
                binding.validate_episode_uniqueness(self.work, altered)
        self.save(Path(rows[1]['batchFolder']) / 'mapping.json', [])
        with self.assertRaises(ValueError): binding.validate_episode_uniqueness(self.work, rows)

    def test_binding_rejects_recovery_for_running_or_completed_original(self):
        self.run_recovery(True)
        rows = json.loads((self.work / 'order.json').read_bytes())['tasks']
        self.save(self.td / 'status.json', {'state': 'running', 'last_error': recovery.STORAGE_ERROR})
        with self.assertRaises(ValueError): recovery.queue.qa.binding.validate_episode_uniqueness(self.work, rows)


if __name__ == '__main__': unittest.main()
