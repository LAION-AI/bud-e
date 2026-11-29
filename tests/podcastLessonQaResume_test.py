import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('lesson_qa_resume_test', SCRIPTS / 'watch-new-lesson-qa.py')
worker = importlib.util.module_from_spec(spec); spec.loader.exec_module(worker)
cache = worker.cache


class CacheTest(unittest.TestCase):
    def test_partial_turn_is_not_a_hit_completed_turn_resumes(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            out = cache.directory(folder, 'a' * 64, {'raw': 'source'}, True)
            (out / 'turn-0003.wav').write_bytes(b'PCM')
            self.assertIsNone(cache.turn(out, 3, 'a' * 64))
            row = {'turn': 3, 'text': 'Kein Test.', 'clipSha256': cache.digest(out / 'turn-0003.wav'), 'passed': False}
            cache.save_turn(out, 3, 'a' * 64, row)
            self.assertEqual(cache.turn(out, 3, 'a' * 64), row)
            self.assertFalse(cache.turn(out, 3, 'a' * 64)['passed'])
            self.assertEqual(cache.directory(folder, 'a' * 64, {'raw': 'source'}, True), out)

    def test_changed_clip_and_engine_cannot_reuse_turn(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name); clip = folder / 'turn-0000.wav'; clip.write_bytes(b'PCM')
            cache.save_turn(folder, 0, 'engine-1', {'clipSha256': cache.digest(clip)})
            with self.assertRaises(ValueError): cache.turn(folder, 0, 'engine-2')
            clip.write_bytes(b'different')
            with self.assertRaises(ValueError): cache.turn(folder, 0, 'engine-1')

    def test_source_helper_model_and_mode_each_invalidate_cache(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name); source = folder / 'input.json'; source.write_text('source')
            models = folder / 'model'; models.mkdir(); model = models / 'model.bin'; model.write_bytes(b'model')
            first = cache.fingerprint([source], [models], {'selective': True})
            self.assertEqual(first, cache.fingerprint([source], [models], {'selective': True}))
            self.assertNotEqual(first, cache.fingerprint([source], [models], {'selective': False}))
            model.write_bytes(b'other-model')
            self.assertNotEqual(first, cache.fingerprint([source], [models], {'selective': True}))
            source.write_text('other-source')
            self.assertNotEqual(first, cache.fingerprint([source], [models], {'selective': True}))
            with patch.object(cache, 'HELPERS', cache.HELPERS[:-1]):
                self.assertNotEqual(first, cache.fingerprint([source], [models], {'selective': True}))

    def test_completed_evidence_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / 'proof.json'; cache.immutable(path, {'passed': False})
            before = path.read_bytes(); cache.immutable(path, {'passed': False})
            self.assertEqual(before, path.read_bytes())
            with self.assertRaises(ValueError): cache.immutable(path, {'passed': True})


class WorkerTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.work = self.root / 'work'; self.work.mkdir(mode=0o700)
        self.workspace = self.root / 'qa'; self.workspace.mkdir(mode=0o700)
        self.tasks = [{'id': 'original-a', 'kind': 'lesson', 'batchFolder': '/not-used', 'episodeSha256': 'a' * 64},
                      {'id': 'original-b', 'kind': 'lesson', 'batchFolder': '/not-used-2', 'episodeSha256': 'b' * 64}]
        (self.work / 'order.json').write_text(json.dumps({'tasks': self.tasks})); (self.work / 'order.json').chmod(0o600)
        for task in self.tasks:
            directory = self.work / 'tasks' / task['id']; directory.mkdir(parents=True)
            (directory / 'materialized.json').write_text('{}')
        self.patches = [patch.object(worker, 'PRIVATE', self.root),
                        patch.object(worker.binding.fleet, 'validate_order'),
                        patch.object(worker, 'engine', return_value='current-engine'),
                        patch.object(worker, 'task_key', side_effect=lambda work, task, engine: task['id'] + engine),
                        patch.object(worker, 'command_for', side_effect=lambda work, task, folder: (['review', task['id']], {'raw': 'preserved'}))]
        for item in self.patches: item.start()
        self.calls = []

    def tearDown(self):
        for item in reversed(self.patches): item.stop()
        self.temporary.cleanup()

    def runner(self, command, log, progress):
        self.calls.append(command)
        out = self.root / ('result-' + command[-1]); out.mkdir(mode=0o700, exist_ok=True)
        cache.immutable(out / 'results.json', {'schema': 'new-lesson-segment-review-v1',
                        'reviewFingerprint': 'fresh', 'parakeetWindowingAlgorithm': worker.retake.fleet.asr.WINDOWING_ALGORITHM,
                        'turns': [{'passed': True}, {'passed': False}]})
        progress({'progress': 'turn-reviewed', 'completed': 2, 'total': 2})
        return {'output': str(out)}

    def test_flag_is_preserved_and_worker_advances_without_repeating(self):
        first = worker.tick(self.work, self.workspace, self.runner)
        self.assertEqual(first['phase'], 'needs-turn-resolution')
        self.assertEqual(first['flaggedTurns'], 1)
        second = worker.tick(self.work, self.workspace, self.runner)
        self.assertEqual(second['phase'], 'needs-turn-resolution')
        self.assertEqual(len(self.calls), 2)
        self.assertNotEqual(self.calls[0], self.calls[1])
        third = worker.tick(self.work, self.workspace, self.runner)
        self.assertEqual(third['phase'], 'idle'); self.assertEqual(len(self.calls), 2)
        self.assertEqual(third['counts'], {'needs-turn-resolution': 2})

    def test_crashed_running_state_is_retryable(self):
        directory = self.workspace / self.tasks[0]['id']; directory.mkdir(mode=0o700)
        worker.atomic(directory / 'state.json', {'phase': 'running', 'inputKey': 'original-acurrent-engine', 'attempts': 1})
        result = worker.tick(self.work, self.workspace, self.runner)
        self.assertEqual(result['phase'], 'needs-turn-resolution'); self.assertEqual(result['attempts'], 2)

    def test_failure_is_explicit_backed_off_and_does_not_block_other_tasks(self):
        def fail(*args): raise RuntimeError('visible diagnostic failure')
        first = worker.tick(self.work, self.workspace, fail)
        self.assertEqual(first['phase'], 'error-backoff'); self.assertIn('visible', first['error'])
        self.assertGreater(first['retryAfter'], worker.time.time())
        worker.tick(self.work, self.workspace, self.runner)
        self.assertEqual(self.calls, [['review', 'original-b']])
        summary = worker.read(self.workspace / 'status.json')
        self.assertEqual(summary['counts'], {'error-backoff': 1, 'needs-turn-resolution': 1})

    def test_busy_shared_lock_retries_and_does_not_count_as_accepted(self):
        def busy(*args): raise BlockingIOError('busy')
        result = worker.tick(self.work, self.workspace, busy)
        self.assertEqual(result['phase'], 'waiting-shared-asr-lock')
        self.assertFalse(result['releaseApproved'])

    def test_changed_engine_restarts_qa_instead_of_using_old_status(self):
        worker.tick(self.work, self.workspace, self.runner)
        with patch.object(worker, 'engine', return_value='new-engine'):
            result = worker.tick(self.work, self.workspace, self.runner)
        self.assertEqual(result['attempts'], 1)
        self.assertEqual(self.calls, [['review', 'original-a'], ['review', 'original-a']])

    def test_changed_completed_result_is_reported(self):
        worker.tick(self.work, self.workspace, self.runner)
        result = self.root / 'result-original-a' / 'results.json'
        result.write_text('{}')
        state = worker.tick(self.work, self.workspace, self.runner)
        self.assertEqual(state['phase'], 'error-backoff'); self.assertIn('review changed', state['error'])

    def test_priority_changes_review_order_only(self):
        tasks = [{'id': 'ordinary', 'kind': 'lesson'}, {'id': worker.PRIORITY[1], 'kind': 'retake'},
                 {'id': worker.PRIORITY[0], 'kind': 'retake'}]
        before = json.dumps(tasks)
        self.assertEqual([x['id'] for x in worker.ordered(tasks)], [*worker.PRIORITY, 'ordinary'])
        self.assertEqual(json.dumps(tasks), before)

    def test_explicit_recovery_priority_is_also_used_for_review(self):
        path=self.work/'priority.local.json'
        path.write_text(json.dumps({'version':1,'tasks':['original-b']}));path.chmod(0o600)
        worker.tick(self.work,self.workspace,self.runner)
        self.assertEqual(self.calls,[['review','original-b']])
        self.assertEqual(worker.read(self.work/'order.json')['tasks'],self.tasks)

    def test_published_source_is_not_reviewed_again(self):
        with patch.object(worker,'published_sources',return_value={'original-a':{'path':'checked receipt','sha256':'a'*64}}):
            result=worker.tick(self.work,self.workspace,self.runner)
        self.assertEqual(self.calls,[['review','original-b']])
        self.assertEqual(worker.read(self.workspace/'original-a/state.json')['phase'],'published')
        self.assertEqual(result['phase'],'needs-turn-resolution')


class StorageCommandTest(unittest.TestCase):
    def test_original_and_retake_use_adapter_without_changing_recognizer_arguments(self):
        with patch.object(worker,'original_config',return_value=({'pins':'kept'},Path('/binding'))):
            command,evidence=worker.command_for(Path('/work'),{'kind':'lesson','batchFolder':'/batch'},Path('/qa'))
        self.assertEqual(command[1:4],[str(SCRIPTS/'run-podcast-review.py'),'original','/batch'])
        self.assertIn('--resume',command);self.assertEqual(evidence['binding'],'/binding')
        with patch.object(worker,'retake_config',return_value=({'original_batch':'/batch','source_task_id':'kept'},Path('/args'))):
            command,evidence=worker.command_for(Path('/work'),{'kind':'retake'},Path('/qa'))
        self.assertEqual(command[1:5],[str(SCRIPTS/'run-podcast-review.py'),'retake','--selective','--resume'])
        self.assertEqual(command[-4:],['--original-batch','/batch','--source-task-id','kept'])


if __name__ == '__main__':
    unittest.main()
