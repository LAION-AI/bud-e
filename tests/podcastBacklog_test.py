"""Queue safety checks use disposable fixtures, never a synthesis request."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('backlog', ROOT / 'scripts/run-podcast-backlog.py')
backlog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backlog)


class BacklogTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.repo = Path(self.temp.name)
        self.lesson = self.repo / 'learning-paths/test/01-path.json'
        self.script = self.repo / 'podcast-scripts/test/01-path.json'
        self.lesson.parent.mkdir(parents=True)
        self.script.parent.mkdir(parents=True)
        self.lesson.write_text(json.dumps({'title': {'de': 'Beispiel'}, 'screens': [{}]}))
        self.data = {'pathFile': '01-path.json', 'title': 'Beispiel',
                     'turns': ['Dieser vollständige Beispielsatz enthält genau acht Wörter zum Prüfen.'] * 20,
                     'thinkingAfter': [5, 15],
                     'coverage': {'screens': ['Beispiel'], 'cloze': ['Wort'], 'compare': 'Vergleich', 'reflect': 'Alltag'}}
        self.script.write_text(json.dumps(self.data))
        self.task = {'series': {'scripts': 'test'},
                     'targets': [{'source': 'learning-paths/test/01-path.json', 'number': 1}]}

    def tearDown(self):
        self.temp.cleanup()

    def test_complete_authored_script_is_ready(self):
        self.assertEqual(backlog.readiness(self.task, self.repo), 'script-ready')

    def test_selection_is_explicit_and_finite(self):
        path = self.repo / 'selection.json'
        path.write_text(json.dumps({'language': 'de', 'bestOf': 8, 'requested': 2,
                                    'paths': [{'id': 'a'}, {'id': 'b'}]}))
        self.assertEqual(backlog.load_selection(path), {'a', 'b'})
        tasks = [{'targets': [{'id': 'a'}, {'id': 'b'}]}, {'targets': [{'id': 'c'}]}]
        self.assertEqual(backlog.select_tasks(tasks, {'a', 'b'}), tasks[:1])

    def test_full_queue_backoff_is_shared_and_honours_retry_after(self):
        self.assertEqual(backlog.shared_retry_at({'status': 429, 'retryAt': 250}, 100), 250)
        self.assertEqual(backlog.shared_retry_at({'status': 429, 'retryAt': 90}, 100), 160)
        self.assertEqual(backlog.shared_retry_at({'status': 200}, 100), 0)

    def test_selection_cannot_sneak_in_unrequested_batch_partner(self):
        with self.assertRaisesRegex(RuntimeError, 'unrequested'):
            backlog.select_tasks([{'targets': [{'id': 'a'}, {'id': 'b'}]}], {'a'})

    def test_selection_rejects_unknown_lesson(self):
        with self.assertRaisesRegex(RuntimeError, 'unknown'):
            backlog.select_tasks([], {'missing'})

    def test_selection_rejects_empty_duplicate_and_wrong_quality(self):
        path = self.repo / 'selection.json'
        for ids, quality in [([], 8), (['a', 'a'], 8), (['a'], 4)]:
            path.write_text(json.dumps({'language': 'de', 'bestOf': quality, 'requested': len(ids),
                                        'paths': [{'id': i} for i in ids]}))
            with self.assertRaises(RuntimeError):
                backlog.load_selection(path)

    def test_missing_script_is_not_a_running_job(self):
        self.script.unlink()
        self.assertEqual(backlog.readiness(self.task, self.repo), 'needs-script')

    def test_malformed_script_is_held_not_crashing_or_submitted(self):
        self.script.write_text('{')
        self.assertEqual(backlog.readiness(self.task, self.repo), 'invalid-script')

    def test_wrong_lesson_or_missing_screen_is_held(self):
        self.data['coverage']['screens'] = []
        self.script.write_text(json.dumps(self.data))
        self.assertEqual(backlog.readiness(self.task, self.repo), 'invalid-script')

    def test_long_speech_is_held_instead_of_truncating(self):
        self.data['turns'][0] = 'Wort ' * 46
        self.script.write_text(json.dumps(self.data))
        self.assertEqual(backlog.readiness(self.task, self.repo), 'invalid-script')

    def test_published_lesson_never_resubmitted(self):
        self.lesson.write_text(json.dumps({'title': {'de': 'Beispiel'}, 'screens': [{}],
                                          'podcast': {'language': 'de'}}))
        self.assertEqual(backlog.readiness(self.task, self.repo), 'already-published')

    def test_duplicate_numbered_scripts_are_not_guessed(self):
        (self.script.parent / '01-other.json').write_text(self.script.read_text())
        self.assertEqual(backlog.readiness(self.task, self.repo), 'invalid-script')

    def test_real_registry_keeps_persistent_batch_numbers(self):
        registry, tasks = backlog.inventory()
        self.assertEqual(registry['counts']['total'], len(registry['paths']))
        self.assertEqual(len({t['id'] for t in tasks}), len(tasks))
        self.assertTrue(all(t['series']['bestOf'] == 8 for t in tasks))
        self.assertEqual(next(t for t in tasks if t['id'] == 'grundbildung/2')['batch'], 2)

    def test_retake_store_cannot_leak_into_normal_submission(self):
        task = {'series': {'scope': 'test'}, 'batch': 1}
        with mock.patch.dict(os.environ, {'PODCAST_PRODUCTION_DIR': '/private/old-retake'}):
            with mock.patch.object(backlog.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as call:
                self.assertTrue(backlog.client(task, 'status', self.repo / 'client.log'))
                env = call.call_args.kwargs['env']
                self.assertNotIn('PODCAST_PRODUCTION_DIR', env)
                self.assertEqual(env['PODCAST_SERIES'], 'test')
                self.assertEqual(env['PODCAST_BEST_OF'], '8')

    def test_published_status_is_not_reported_as_waiting_for_editor(self):
        folder = self.repo / 'batch'
        folder.mkdir()
        (folder / 'status.json').write_text(json.dumps({'state': 'completed'}))
        (folder / 'review-finished.json').write_text(json.dumps({'exitCode': 0}))
        task = {'folder': folder, 'id': 'test/1', 'targets': [{'id': 'test/path', 'status': 'published'}]}
        self.assertEqual(backlog.summary(task)['state'], 'published')


if __name__ == '__main__':
    unittest.main()
