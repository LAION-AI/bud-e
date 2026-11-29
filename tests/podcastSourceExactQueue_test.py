import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'; sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('source_exact_queue_test', SCRIPTS / 'queue-source-exact-lesson-retakes.py')
queue = importlib.util.module_from_spec(spec); spec.loader.exec_module(queue)


class SourceExactQueueTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(); self.root = Path(self.temporary.name)
        self.work = self.root / 'work'; self.work.mkdir(); self.output = self.root / 'output'; self.output.mkdir()
        self.batch = self.root / 'original'; self.batch.mkdir(); self.source_id = 'lesson-' + 'a' * 64
        (self.batch / 'report.json').write_text('{}')
        self.order = {'version': 1, 'language': 'de', 'bestOf': 8,
            'servers': [{'id': 'new', 'base': 'https://new.example', 'initialWeight': 1}, {'id': 'old', 'base': 'https://old.example', 'initialWeight': 1}],
            'tasks': [{'id': self.source_id, 'kind': 'lesson', 'batchFolder': str(self.batch), 'episodeSha256': 'b' * 64}]}
        (self.work / 'order.json').write_bytes(queue.encoded(self.order))
        self.binding = self.root / 'binding.json'; self.binding.write_text('{"schema":"synthetic-test"}')
        self.segment = self.root / 'results.json'
        self.segment.write_bytes(queue.encoded({'binding': queue.read(self.binding), 'bindingSha256': queue.cache.digest(self.binding),
            'turns': [{'turn': 0, 'passed': False, 'text': 'Nicht drei.', 'clipSha256': 'c' * 64}]}))
        self.state = self.root / 'state.json'; self.state.write_bytes(queue.encoded({'reviewPath': str(self.segment), 'reviewSha256': queue.cache.digest(self.segment),
            'evidence': {'taskId': self.source_id, 'binding': str(self.binding), 'pins': str(self.root / 'pins'), 'selection': str(self.root / 'selection')}}))
        self.episode = {'language': 'de', 'options': {'best_of': 8, 'temperature': 1, 'cfg': 2.5},
                        'turns': [{'type': 'speech', 'text': 'Nicht drei.'}]}
        self.mapping = [{'sourceTurn': 0, 'beforeText': 'Nicht drei.', 'sourceClipSha256': 'c' * 64}]

    def tearDown(self): self.temporary.cleanup()

    def build(self, *args):
        selection = queue.read(args[3]); self.assertEqual(selection['turns'], [{'turn': 0}])
        return self.episode, self.mapping, {'sourceTaskId': self.source_id}

    def test_exact_append_preserves_every_previous_field_and_prefix_bytes(self):
        original = (self.work / 'order.json').read_bytes()
        task = {'id': 'new', 'kind': 'retake', 'batchFolder': '/new', 'episodeSha256': 'd' * 64}
        result = queue.append_task_bytes(original, task)
        self.assertEqual(json.loads(result), {**self.order, 'tasks': [*self.order['tasks'], task]})
        before_tasks = original.index(b'"tasks": [')
        self.assertEqual(original[:before_tasks], result[:before_tasks])
        self.assertIn(queue.encoded(self.order['tasks'][0]).replace(b'\n', b'\n    '), result)
        self.assertEqual(queue.qa.bootstrap.compact_task_prefix(result, self.order), original)

    def test_queue_is_source_exact_and_second_run_never_duplicates(self):
        ledger = self.work / 'rate-ledger.local.json'; ledger.write_bytes(b'unchanged-rate-ledger')
        snapshot = self.work / 'original-snapshot.json'; snapshot.write_bytes((self.work / 'order.json').read_bytes())
        with patch.object(queue.prepare, 'build', side_effect=self.build) as build:
            result = queue.queue(self.work, self.state, self.output)
            self.assertEqual(result['phase'], 'queued-source-exact-retake'); self.assertFalse(result['submittedDirectly'])
            second = queue.queue(self.work, self.state, self.output)
            self.assertEqual(second['phase'], 'no-uncovered-failed-turns'); self.assertEqual(build.call_count, 1)
        current = queue.read(self.work / 'order.json')
        self.assertEqual(len(current['tasks']), 2); self.assertEqual(current['tasks'][0], self.order['tasks'][0])
        self.assertEqual(current['servers'], self.order['servers']); self.assertEqual(ledger.read_bytes(), b'unchanged-rate-ledger')
        self.assertEqual(json.loads(snapshot.read_bytes()), self.order)
        new_episode = queue.read(Path(current['tasks'][-1]['batchFolder']) / 'episode.json')
        self.assertEqual(new_episode, self.episode)

    def test_existing_identical_episode_is_not_appended(self):
        duplicate = {'id': 'already-exists', 'kind': 'retake', 'batchFolder': str(self.root / 'existing'),
                     'episodeSha256': hashlib.sha256(queue.encoded(self.episode)).hexdigest()}
        self.order['tasks'].append(duplicate); (self.work / 'order.json').write_bytes(queue.encoded(self.order))
        before = (self.work / 'order.json').read_bytes()
        with patch.object(queue.prepare, 'build', side_effect=self.build):
            result = queue.queue(self.work, self.state, self.output)
        self.assertEqual(result['phase'], 'existing-identical-episode'); self.assertEqual(before, (self.work / 'order.json').read_bytes())

    def test_changed_source_review_or_order_does_not_get_overwritten(self):
        self.segment.write_bytes(self.segment.read_bytes() + b' ')
        with self.assertRaises(ValueError): queue.queue(self.work, self.state, self.output)
        before = (self.work / 'order.json').read_bytes()
        with self.assertRaises(ValueError): queue.replace_exact(self.work / 'order.json', b'not-current', b'bad')
        self.assertEqual(before, (self.work / 'order.json').read_bytes())

    def test_pre_conversion_slice_flags_do_not_queue_false_whole_lesson_retake(self):
        (self.batch / 'report.json').write_text('{"voice_conversion":{"present":true}}')
        before = (self.work / 'order.json').read_bytes()
        with patch.object(queue.prepare, 'build') as build:
            result = queue.queue(self.work, self.state, self.output)
        self.assertEqual(result['phase'], 'held-source-timeline-mismatch'); self.assertFalse(result['submittedDirectly'])
        self.assertEqual(before, (self.work / 'order.json').read_bytes()); build.assert_not_called()

    def test_interrupted_append_retries_after_an_unrelated_legitimate_append(self):
        with patch.object(queue.prepare, 'build', side_effect=self.build), \
                patch.object(queue, 'replace_exact', side_effect=ValueError('interrupted before atomic append')):
            with self.assertRaises(ValueError): queue.queue(self.work, self.state, self.output)
        path = self.work / 'order.json'
        unrelated = {'id': 'unrelated', 'kind': 'retake', 'batchFolder': str(self.root / 'other'), 'episodeSha256': 'f' * 64}
        path.write_bytes(queue.append_task_bytes(path.read_bytes(), unrelated))
        with patch.object(queue.prepare, 'build', side_effect=self.build):
            result = queue.queue(self.work, self.state, self.output)
        self.assertEqual(result['phase'], 'queued-source-exact-retake')
        order = queue.read(path); self.assertEqual(len(order['tasks']), 3)
        self.assertEqual(order['tasks'][0], self.order['tasks'][0]); self.assertEqual(order['tasks'][1], unrelated)
        self.assertEqual(len(list(self.output.rglob('append-intent-*.json'))), 2)


if __name__ == '__main__': unittest.main()
