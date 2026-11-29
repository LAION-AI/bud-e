import importlib.util
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import urllib.error

spec = importlib.util.spec_from_file_location('podcast_fleet', Path(__file__).parents[1] / 'scripts/podcast_fleet.py')
fleet = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fleet)

class FleetTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.batch = self.root / 'batch'
        self.batch.mkdir(mode=0o700)
        (self.batch / 'episode.json').write_text(json.dumps({'language': 'de', 'options': {'best_of': 8}, 'turns': [{'type': 'speech', 'text': 'eins zwei'}]}))
        (self.batch / 'mapping.json').write_text('[]')
        self.servers = [{'id': 'new', 'base': 'https://new.example', 'initialWeight': .9}, {'id': 'old', 'base': 'https://old.example/podcast', 'initialWeight': .1}]
        self.task = {'id': 'test', 'kind': 'lesson', 'batchFolder': str(self.batch), 'episodeSha256': fleet.digest(self.batch / 'episode.json')}
        fleet.save(self.root / 'order.json', {'version': 1, 'language': 'de', 'bestOf': 8, 'servers': self.servers, 'tasks': [self.task]})
        self.worker = fleet.Fleet(self.root)
        self.health = {s['id']: {'jobs': {}, 'max_queue': 32} for s in self.servers}

    def tearDown(self): self.tmp.cleanup()

    def test_ratio_weighted_cost(self):
        h = {}
        for _ in range(100):
            s = fleet.choose_server(self.servers, self.health, h, 100, 8)
            h.setdefault('assignments', []).append({'server': s['id'], 'cost': 8})
        self.assertEqual(sum(x['server'] == 'new' for x in h['assignments']), 90)

    def test_queue_and_hourly_limit(self):
        self.health['new']['jobs'] = {'queued': 32}
        self.assertEqual(fleet.choose_server(self.servers, self.health, {}, 100)['id'], 'old')
        self.assertIsNone(fleet.choose_server(self.servers, self.health, {'old': [99] * 6}, 100))

    def test_completed_local_reuses_only_unchanged_bound_evidence(self):
        directory = self.worker.taskdir(self.task)
        directory.mkdir(parents=True)
        for name in ('original.mp3', 'report.json'):
            (directory / name).write_bytes(name.encode())
            (self.batch / name).write_bytes(name.encode())
        receipt = {'server': 'new', 'base': self.servers[0]['base'],
                   'digest': self.task['episodeSha256'], 'job_id': 'job'}
        manifest = {'audioSha256': fleet.digest(directory / 'original.mp3'),
                    'reportSha256': fleet.digest(directory / 'report.json')}
        fleet.save(directory / 'materialized.json', manifest)
        fleet.save(directory / 'materialization.local.json', {**manifest, 'base': receipt['base'], 'job_id': 'job'})
        fleet.save(directory / 'counted.json', {'at': 100})
        fleet.save(directory / 'status.json', {'state': 'completed'})
        self.assertTrue(self.worker.completed_local(self.task, receipt))
        (self.batch / 'original.mp3').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.worker.completed_local(self.task, receipt)

    def test_uncertain_reuses_original_endpoint_cookie_and_key(self):
        calls = []
        def request(base, path, data=None, headers=None, timeout=30):
            if path.endswith('validate'): return b'{}'
            calls.append((base, headers))
            if len(calls) == 1: raise urllib.error.URLError('lost')
            return b'{"job_id":"job","job_token":"secret"}'
        with patch.object(fleet, 'request', request), patch.object(fleet, 'inspect_server', return_value={'jobs': {}, 'max_queue': 32}):
            self.worker.submit(self.task, self.servers[0], self.worker.check_task(self.task), 100)
            pending = fleet.read(self.worker.taskdir(self.task) / 'submission.local.json')
            self.assertEqual(pending['state'], 'uncertain')
            with self.assertRaises(ValueError): self.worker.submit(self.task, self.servers[1], self.worker.check_task(self.task), 200)
            self.worker.submit(self.task, self.servers[0], self.worker.check_task(self.task), 200)
        self.assertEqual(calls[0], calls[1])
        self.assertEqual((self.worker.taskdir(self.task) / 'receipt.local.json').stat().st_mode & 0o777, 0o600)

    def test_receipt_binding_prevents_token_leak(self):
        receipt = {'server': 'new', 'base': self.servers[1]['base'], 'digest': self.task['episodeSha256'], 'job_id': 'x', 'job_token': 'secret'}
        with patch.object(fleet, 'request') as request:
            with self.assertRaises(ValueError): self.worker.poll(self.task, receipt, 0)
            request.assert_not_called()

    def test_retry_after_and_changed_script(self):
        self.assertEqual(fleet.retry_after('120', 100), 220)
        (self.batch / 'episode.json').write_text('{}')
        with self.assertRaises(ValueError): self.worker.check_task(self.task)

    def test_health_contract_and_output(self):
        spec = {'paths': {p: {} for p in ('/v1/jobs', '/v1/jobs/{job}', '/v1/jobs/{job}/audio', '/v1/jobs/{job}/report', '/v1/validate')}}
        def request(base, path, data=None, headers=None, timeout=30):
            values = {'/health': {'status': 'ok', 'assets_ready': True, 'jobs': {}, 'max_queue': 32}, '/openapi.json': spec, '/v1/voices': {'voices': [{'id': 'reference_s1'}, {'id': 'reference_s2'}]}, '/v1/jobs/job': {'state': 'completed'}, '/v1/jobs/job/report': {'turns': []}}
            return b'ID3' + b'x' * 200 if path.endswith('/audio') else json.dumps(values[path]).encode()
        receipt = {'server': 'new', 'base': self.servers[0]['base'], 'digest': self.task['episodeSha256'], 'job_id': 'job', 'job_token': 'secret'}
        with patch.object(fleet, 'request', request):
            self.assertEqual(fleet.inspect_server(self.servers[0])['max_queue'], 32)
            self.assertEqual(self.worker.poll(self.task, receipt, 100), 'completed')
            self.assertEqual(self.worker.poll(self.task, receipt, 100), 'completed')
        self.assertTrue((self.batch / 'original.mp3').exists())
        self.assertEqual(json.loads((self.batch / 'report.json').read_text()), {'turns': []})

    def test_imported_rate_assignment(self):
        now = time.time()
        fleet.save(self.batch / 'submission.local.json', {'base': self.servers[0]['base'], 'digest': self.task['episodeSha256']})
        fleet.save(self.batch / 'receipt.local.json', {'base': self.servers[0]['base'], 'job_id': 'job', 'job_token': 'private'})
        with patch.object(fleet, 'inspect_server', return_value={'jobs': {}, 'max_queue': 32}), patch.object(self.worker, 'poll', return_value='running'):
            self.worker.tick()
            self.worker.tick()
        self.assertEqual(len(self.worker.history['new']), 1)
        self.assertGreaterEqual(self.worker.history['new'][0], now)
        self.assertEqual(self.worker.history['assignments'], [{'server': 'new', 'cost': 16}])
        imported = fleet.read(self.worker.taskdir(self.task) / 'receipt.local.json')
        self.assertLessEqual(imported['submittedAt'], time.time())
        self.assertNotIn('private', (self.root / 'status.json').read_text())

    def test_partial_materialize_resume_and_foreign_rejection(self):
        receipt = {'server': 'new', 'base': self.servers[0]['base'], 'digest': self.task['episodeSha256'], 'job_id': 'job', 'job_token': 'secret'}
        def request(base, path, data=None, headers=None, timeout=30):
            if path.endswith('/audio'): return b'ID3' + b'x' * 200
            if path.endswith('/report'): return b'{"turns": []}'
            return b'{"state":"completed","elapsed_seconds":115}'
        original = fleet.atomic_new
        def crash(path, data):
            if path == self.batch / 'report.json': raise OSError('simulated crash')
            return original(path, data)
        with patch.object(fleet, 'request', request), patch.object(fleet, 'atomic_new', crash):
            with self.assertRaises(OSError): self.worker.poll(self.task, receipt, 200)
        self.assertTrue((self.batch / 'original.mp3').exists())
        self.assertFalse((self.batch / 'report.json').exists())
        with patch.object(fleet, 'request', request):
            self.assertEqual(self.worker.poll(self.task, receipt, 300), 'completed')
        self.assertEqual(self.worker.history['throughput']['new']['seconds'], 115)
        (self.batch / 'original.mp3').write_bytes(b'foreign')
        with patch.object(fleet, 'request', request), self.assertRaises(ValueError):
            self.worker.poll(self.task, receipt, 400)
        self.assertEqual((self.batch / 'original.mp3').read_bytes(), b'foreign')

    def test_429_and_maximum_attempts(self):
        calls = []
        def request(base, path, data=None, headers=None, timeout=30):
            if path.endswith('validate'): return b'{}'
            calls.append((base, headers))
            raise urllib.error.HTTPError(base, 429, 'limited', {'Retry-After': '90'}, None)
        with patch.object(fleet, 'request', request), patch.object(fleet, 'inspect_server', return_value={'jobs': {}, 'max_queue': 32}):
            episode = self.worker.check_task(self.task)
            self.worker.submit(self.task, self.servers[0], episode, 100)
            p = fleet.read(self.worker.taskdir(self.task) / 'submission.local.json')
            self.assertEqual((p['state'], p['retryAt']), ('rate-limited', 190))
            self.worker.submit(self.task, self.servers[0], episode, 150)
            with self.assertRaises(ValueError): self.worker.submit(self.task, self.servers[1], episode, 200)
            self.worker.submit(self.task, self.servers[0], episode, 200)
            self.worker.submit(self.task, self.servers[0], episode, 300)
            self.worker.submit(self.task, self.servers[0], episode, 400)
        self.assertEqual(len(calls), 4)  # Confirmed 429 resumes, not a permanent failure.
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(calls[1], calls[2])

    def test_exhausted_uncertain_submission_stays_blocked(self):
        folder = self.worker.taskdir(self.task)
        fleet.save(folder / 'submission.local.json', {
            'server':'new','base':self.servers[0]['base'],'digest':self.task['episodeSha256'],
            'cookie':'podcast_client=same','idempotencyKey':'same','attempts':3,'state':'uncertain','retryAt':0})
        with patch.object(fleet, 'request') as request:
            self.worker.submit(self.task, self.servers[0], self.worker.check_task(self.task), 100)
        request.assert_not_called()

    def test_adapting_weight(self):
        history = {'capacitySamples': {'new': {'a': {'cost': 100, 'start': 1, 'end': 101}, 'b': {'cost': 100, 'start': 101, 'end': 201}}, 'old': {'a': {'cost': 100, 'start': 1, 'end': 101}, 'b': {'cost': 100, 'start': 1, 'end': 101}}}, 'assignments': [{'server': 'new', 'cost': 90}, {'server': 'old', 'cost': 10}]}
        self.assertEqual(fleet.choose_server(self.servers, self.health, history, 100, 10)['id'], 'old')
        self.assertEqual(fleet.observed_capacity(list(history['capacitySamples']['old'].values()))['maxObservedConcurrent'], 2)
        self.assertEqual(fleet.observed_capacity(list(history['capacitySamples']['new'].values()))['maxObservedConcurrent'], 1)
        history['capacitySamples']['old'].pop('b')
        self.assertEqual(fleet.choose_server(self.servers, self.health, history, 100, 10)['id'], 'new')

    def test_completed_runtime_stops_growing(self):
        receipt = {'server': 'new', 'base': self.servers[0]['base'], 'digest': self.task['episodeSha256'], 'job_id': 'job', 'job_token': 'secret', 'submittedAt': 1}
        folder = self.worker.taskdir(self.task)
        fleet.save(folder / 'receipt.local.json', receipt)
        fleet.save(folder / 'status.json', {'state': 'completed', 'elapsed_seconds': 115, 'worker_seconds': 100})
        with patch.object(fleet, 'inspect_server', return_value={'jobs': {}, 'max_queue': 32}), patch.object(self.worker, 'poll', return_value='completed'):
            with patch.object(fleet.time, 'time', return_value=500): first = self.worker.tick()
            with patch.object(fleet.time, 'time', return_value=600): second = self.worker.tick()
        self.assertEqual(first['tasks'][0]['runtimeSeconds'], 115)
        self.assertEqual(second['tasks'][0]['runtimeSeconds'], 115)

    def test_new_post_checks_live_health(self):
        with patch.object(fleet, 'request', return_value=b'{}') as request, patch.object(fleet, 'inspect_server', return_value={'jobs': {'running': 32}, 'max_queue': 32}):
            with self.assertRaises(ValueError): self.worker.submit(self.task, self.servers[0], self.worker.check_task(self.task), 100)
        self.assertEqual(request.call_count, 1)  # validate only, no job POST
        self.assertFalse((self.worker.taskdir(self.task) / 'submission.local.json').exists())

    def test_preferred_server_waits_without_failover(self):
        self.task['preferredServer'] = 'old'
        self.worker.order['tasks'] = [self.task]
        def inspect(server):
            if server['id'] == 'old': raise OSError('offline')
            return {'jobs': {}, 'max_queue': 32}
        with patch.object(fleet, 'inspect_server', side_effect=inspect), patch.object(self.worker, 'submit') as submit:
            result = self.worker.tick()
            self.assertEqual(result['tasks'][0]['state'], 'waiting')
            submit.assert_not_called()
        self.worker.history['blockedUntil'] = {'old': time.time() + 300}
        with patch.object(fleet, 'inspect_server', return_value={'jobs': {}, 'max_queue': 32}), patch.object(self.worker, 'submit') as submit:
            self.worker.tick()
            submit.assert_not_called()

    def test_preferred_server_validation_and_existing_receipt_binding(self):
        order = dict(self.worker.order)
        order['tasks'] = [{**self.task, 'preferredServer': 'elsewhere'}]
        with self.assertRaises(ValueError): fleet.validate_order(order)
        self.worker.order['tasks'][0]['preferredServer'] = 'old'
        receipt = {'server': 'new', 'base': self.servers[0]['base'], 'digest': self.task['episodeSha256'], 'job_id': 'job', 'job_token': 'secret'}
        fleet.save(self.worker.taskdir(self.task) / 'receipt.local.json', receipt)
        with patch.object(fleet, 'inspect_server', return_value={'jobs': {}, 'max_queue': 32}), patch.object(self.worker, 'poll', return_value='running') as poll, patch.object(self.worker, 'submit') as submit:
            self.worker.tick()
            self.assertEqual(poll.call_args.args[1]['base'], self.servers[0]['base'])
            submit.assert_not_called()

if __name__ == '__main__': unittest.main()
