"""No models or services: exact legacy recovery and deterministic hold tests."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('lesson_qa_holds_test', SCRIPTS / 'watch-new-lesson-qa.py')
worker = importlib.util.module_from_spec(spec); spec.loader.exec_module(worker)


class ProvenanceRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(); self.root = Path(self.temporary.name)
        self.backups = self.root / 'preparation-backups'; self.backups.mkdir(mode=0o700)
        self.patch = patch.object(worker, 'PRIVATE', self.root); self.patch.start()
        self.prep = self.root / 'preparation.json'
        self.selection = self.root / 'selection.json'; self.save(self.selection, {'paths': []})
        self.legacy = self.backups / 'original.json'
        self.save(self.legacy, {'registrySha256': 'a' * 64, 'batches': [{'id': 'one', 'episodeSha256': 'b' * 64}]})
        self.proposal = self.root / 'proposal.json'
        self.save(self.proposal, {'preparationSha256': worker.cache.digest(self.legacy)})
        self.migrated = {**worker.read(self.legacy), 'batches': [
            {**worker.read(self.legacy)['batches'][0], 'registryEntrySha256': 'c' * 64}],
            'registryScopeMigration': {'schema': 'registry-entry-pin-migration-v1',
                'legacyPreparationSha256': worker.cache.digest(self.legacy),
                'selectionSha256': worker.cache.digest(self.selection),
                'proposalSha256': worker.cache.digest(self.proposal), 'legacyRegistrySha256': 'a' * 64}}
        self.save(self.prep, self.migrated)

    def tearDown(self):
        self.patch.stop(); self.temporary.cleanup()

    def save(self, path, value):
        path.write_text(json.dumps(value)); path.chmod(0o600)

    def test_only_exact_backup_and_additive_entry_pins_are_accepted(self):
        before = self.prep.read_bytes(), self.legacy.read_bytes()
        self.assertEqual(worker.proposal_preparation(self.prep, self.selection, self.proposal), self.legacy)
        self.assertEqual((self.prep.read_bytes(), self.legacy.read_bytes()), before)

    def test_changed_episode_or_migration_pin_is_rejected(self):
        self.migrated['batches'][0]['episodeSha256'] = 'd' * 64
        self.save(self.prep, self.migrated)
        with self.assertRaisesRegex(worker.ReviewHold, 'more than registry entry pins'):
            worker.proposal_preparation(self.prep, self.selection, self.proposal)
        self.migrated['registryScopeMigration']['selectionSha256'] = 'e' * 64
        self.save(self.prep, self.migrated)
        with self.assertRaisesRegex(worker.ReviewHold, 'matching additive migration'):
            worker.proposal_preparation(self.prep, self.selection, self.proposal)

    def test_missing_or_wrong_legacy_backup_is_a_hold_not_reconstruction(self):
        self.legacy.write_text('{}')
        with self.assertRaisesRegex(worker.ReviewHold, 'Missing exact provenance artifact'):
            worker.proposal_preparation(self.prep, self.selection, self.proposal)

    def test_exact_selection_without_selection_in_filename_is_found(self):
        path = self.root / 'wellen-retake-zeitgrenze-002.json'
        self.save(path, {'turns': [24]})
        self.assertEqual(worker.hash_lookup(worker.cache.digest(path), self.root.rglob('*.json')), path)

    def test_symlink_cannot_supply_missing_provenance(self):
        target = self.root / 'linked.json'; target.symlink_to(self.legacy)
        with self.assertRaises(worker.ReviewHold):
            worker.hash_lookup(worker.cache.digest(self.legacy), [target])


class HoldSchedulingTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(); self.root = Path(self.temporary.name)
        self.work = self.root / 'work'; self.work.mkdir(mode=0o700)
        self.workspace = self.root / 'qa'; self.workspace.mkdir(mode=0o700)
        self.tasks = [{'id': name, 'kind': 'lesson'} for name in ('first', 'second')]
        (self.work / 'order.json').write_text(json.dumps({'tasks': self.tasks}))
        (self.work / 'order.json').chmod(0o600)
        for task in self.tasks:
            folder = self.work / 'tasks' / task['id']; folder.mkdir(parents=True)
            (folder / 'materialized.json').write_text('{}')
        self.patches = [patch.object(worker, 'PRIVATE', self.root),
            patch.object(worker.binding.fleet, 'validate_order'),
            patch.object(worker, 'engine', return_value='engine'),
            patch.object(worker, 'task_key', side_effect=lambda work, task, engine: task['id'] + engine),
            patch.object(worker, 'command_for', return_value=(['not-executed'], {}))]
        for item in self.patches: item.start()

    def tearDown(self):
        for item in reversed(self.patches): item.stop()
        self.temporary.cleanup()

    def test_held_task_does_not_retry_or_starve_next_task(self):
        calls = []
        def hold(*args):
            calls.append(args)
            raise worker.ReviewHold('held-provenance', 'Missing exact artifact')
        first = worker.tick(self.work, self.workspace, hold)
        self.assertEqual(first['phase'], 'held-provenance'); self.assertNotIn('retryAfter', first)
        self.assertFalse(first['releaseApproved'])
        worker.tick(self.work, self.workspace, hold)
        self.assertEqual(len(calls), 2)
        self.assertEqual(worker.tick(self.work, self.workspace, hold)['phase'], 'idle')
        worker.tick(self.work, self.workspace, hold, only='first', retry_held=True)
        self.assertEqual(len(calls), 3)

    def test_old_86_retry_timeline_failure_becomes_hold_without_launch(self):
        folder = self.workspace / 'first'; folder.mkdir(mode=0o700)
        log = folder / 'old.log'; log.write_text('Traceback:\nValueError: Unverified audio outside retake timeline\n'); log.chmod(0o600)
        worker.atomic(folder / 'state.json', {'phase': 'error-backoff', 'inputKey': 'firstengine',
            'attempts': 86, 'log': str(log), 'retryAfter': worker.time.time() + 3600, 'releaseApproved': False})
        def forbidden(*args): self.fail('Deterministic audio failure must not relaunch')
        result = worker.tick(self.work, self.workspace, forbidden, only='first')
        self.assertEqual(result['phase'], 'held-audio-timeline')
        self.assertEqual(result['attempts'], 86); self.assertNotIn('retryAfter', result)
        self.assertEqual(worker.tick(self.work, self.workspace, forbidden, only='first')['phase'], 'idle')

    def test_shared_lock_or_unrelated_error_is_not_called_timeline_hold(self):
        log = self.root / 'lock.log'; log.write_text('BlockingIOError: Shared ASR lock busy\n'); log.chmod(0o600)
        self.assertIsNone(worker.logged_hold(log))

    def test_real_storage_conflict_holds_but_old_tuple_bug_can_be_retried(self):
        path=self.root/'storage.log'
        path.write_text('podcast_review_storage.CacheEvidenceConflict: Saved review evidence contains different JSON values: results.json\n');path.chmod(0o600)
        self.assertEqual(worker.logged_hold(path).phase,'held-cache-conflict')
        path.write_text('ValueError: Cached evidence changed\n')
        self.assertIsNone(worker.logged_hold(path))


if __name__ == '__main__': unittest.main()
