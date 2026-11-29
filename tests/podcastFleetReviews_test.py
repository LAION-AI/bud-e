import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('fleet_reviews', Path(__file__).parents[1] / 'scripts/watch-podcast-fleet-reviews.py')
watch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watch)


class Process:
    def __init__(self, code=None): self.code = code; self.pid = 12345678
    def poll(self): return self.code


class ReviewWatcherTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.batch = self.root / 'batch'
        self.batch.mkdir(mode=0o700)
        for name in ('episode.json', 'mapping.json', 'original.mp3', 'report.json'):
            (self.batch / name).write_text(name)
        self.task = {'id': 'task', 'kind': 'retake', 'batchFolder': str(self.batch)}
        watch.save(self.root / 'order.json', {'tasks': [self.task]})
        watch.save(self.root / 'status.json', {'tasks': [{'id': 'task', 'state': 'completed'}]})
        watch.save(self.root / 'tasks/task/materialized.json', {})
        self.watcher = watch.Watcher(self.root)

    def tearDown(self): self.temp.cleanup()

    def test_held_is_reviewed_not_retried_and_source_change_retries(self):
        child = Process()
        with patch.object(watch, 'global_review_busy', return_value=False), patch.object(watch.subprocess, 'Popen', return_value=child) as popen:
            first = self.watcher.tick()
            self.assertEqual(first['tasks'][0]['phase'], 'running')
            args = popen.call_args.args[0]
            self.assertIn('--materialized', args)
            out = self.batch / 'private-reviews/review-one'
            out.mkdir(parents=True)
            (out / 'results.json').write_text(json.dumps({'results': [{'passed': False}, {'passed': True}]}))
            state = watch.read(self.watcher.statepath('task'))
            Path(state['stdoutPath']).write_text(json.dumps({'output': str(out), 'passed': 1, 'total': 2}))
            child.code = 0
            result = self.watcher.tick()
            self.assertEqual((result['retakesPassed'], result['retakesHeld'], result['batchReviewed']), (1, 1, 1))
            self.watcher.tick()
            self.assertEqual(popen.call_count, 1)
            (self.batch / 'episode.json').write_text('new')
            self.watcher.tick()
            self.assertEqual(popen.call_count, 2)
        self.assertNotIn('job_token', json.dumps(result))

    def test_failure_retry_backoff_and_three_attempt_cap(self):
        child = Process(1)
        with patch.object(watch, 'global_review_busy', return_value=False), patch.object(watch.subprocess, 'Popen', return_value=child) as popen, patch.object(watch.time, 'time') as now:
            for t in (1000, 1100, 1300):
                now.return_value = t
                self.watcher.tick()
                self.watcher.tick()
            now.return_value = 9999
            result = self.watcher.tick()
            self.assertEqual(result['tasks'][0]['phase'], 'failed')
            self.assertEqual(popen.call_count, 3)

    def test_restart_recovers_success_and_respects_global_lock(self):
        out = self.batch / 'private-reviews/old'
        out.mkdir(parents=True)
        (out / 'results.json').write_text('{"results":[{"passed":true}]}')
        log = self.root / 'log'
        log.write_text(json.dumps({'output': str(out), 'passed': 1, 'total': 1}))
        watch.save(self.watcher.statepath('task'), {'phase': 'running', 'attempts': 1, 'fingerprint': watch.fingerprint(self.batch), 'stdoutPath': str(log)})
        with patch.object(watch, 'global_review_busy', return_value=True), patch.object(watch.subprocess, 'Popen') as popen:
            self.assertTrue(self.watcher.tick()['running'])
            popen.assert_not_called()
        with patch.object(watch, 'global_review_busy', return_value=False), patch.object(watch.subprocess, 'Popen') as popen:
            self.assertEqual(self.watcher.tick()['batchReviewed'], 1)
            popen.assert_not_called()
        self.assertIsNone(watch.read(self.watcher.statepath('task'))['exitCode'])

    def test_only_materialized_completed_and_one_child(self):
        other = self.root / 'other'
        other.mkdir()
        for name in ('episode.json', 'mapping.json', 'original.mp3', 'report.json'): (other / name).write_text(name)
        watch.save(self.root / 'order.json', {'tasks': [self.task, {'id': 'other', 'kind': 'retake', 'batchFolder': str(other)}]})
        watch.save(self.root / 'status.json', {'tasks': [{'id': 'task', 'state': 'completed'}, {'id': 'other', 'state': 'completed'}]})
        watch.save(self.root / 'tasks/other/materialized.json', {})
        with patch.object(watch, 'global_review_busy', return_value=False), patch.object(watch.subprocess, 'Popen', return_value=Process()) as popen:
            self.watcher.tick(); self.watcher.tick()
            self.assertEqual(popen.call_count, 1)

    def test_lesson_stale_running_state_never_consumed(self):
        lesson = {'id': 'lesson', 'kind': 'lesson', 'batchFolder': str(self.batch)}
        watch.save(self.root / 'order.json', {'tasks': [lesson, self.task]})
        stale = {'phase': 'running', 'fingerprint': 'old'}
        watch.save(self.watcher.statepath('lesson'), stale)
        with patch.object(watch, 'global_review_busy', return_value=False), patch.object(watch.subprocess, 'Popen', return_value=Process()) as popen:
            result = self.watcher.tick()
            self.assertEqual(result['tasks'][0]['phase'], 'unsupported-kind')
            self.assertEqual(watch.read(self.watcher.statepath('lesson')), stale)
            self.assertEqual(popen.call_count, 1)

    def test_lesson_turn_retake_never_processed_as_legacy(self):
        lesson = {'id': 'lesson-retake', 'kind': 'retake', 'reviewKind': 'lesson-turn-retake', 'batchFolder': str(self.batch)}
        watch.save(self.root / 'order.json', {'tasks': [lesson, self.task]})
        stale = {'phase': 'running', 'fingerprint': 'old'}
        watch.save(self.watcher.statepath('lesson-retake'), stale)
        with patch.object(watch, 'global_review_busy', return_value=False), patch.object(watch.subprocess, 'Popen', return_value=Process()) as popen:
            result = self.watcher.tick()
            self.assertEqual(result['tasks'][0]['phase'], 'lesson-retake-excluded')
            self.assertEqual(watch.read(self.watcher.statepath('lesson-retake')), stale)
            self.assertEqual(popen.call_count, 1)


if __name__ == '__main__': unittest.main()
