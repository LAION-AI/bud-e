import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('fleet_endpoints', Path(__file__).parents[1] / 'scripts/podcast_fleet.py')
fleet = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fleet)


class EndpointTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.work = Path(self.temp.name)
        self.batch = self.work / 'batch'
        self.batch.mkdir(mode=0o700)
        fleet.save(self.batch / 'episode.json', {'language': 'de', 'options': {'best_of': 8}, 'turns': []})
        fleet.save(self.batch / 'mapping.json', [])
        self.servers = [
            {'id': 'new', 'base': 'https://retired.example', 'initialWeight': .9},
            {'id': 'old', 'base': 'https://old.example/podcast', 'initialWeight': .1},
        ]
        self.task = {'id': 'test', 'kind': 'lesson', 'batchFolder': str(self.batch),
                     'episodeSha256': fleet.digest(self.batch / 'episode.json')}
        fleet.save(self.work / 'order.json', {'version': 1, 'language': 'de', 'bestOf': 8,
                                            'servers': self.servers, 'tasks': [self.task]})
        self.override = {'version': 1, 'servers': {'new': {
            'originalBase': 'https://retired.example', 'endpoint': 'https://replacement.example',
            'approvedBy': 'user', 'verifiedJobId': 'existing-job'}}}
        fleet.save(self.work / 'endpoints.local.json', self.override)

    def tearDown(self):
        self.temp.cleanup()

    def test_tunnel_changes_transport_not_receipt_provenance(self):
        worker = fleet.Fleet(self.work)
        before = (self.work / 'order.json').read_bytes()
        receipt = {'server': 'new', 'base': 'https://retired.example',
                   'digest': self.task['episodeSha256'], 'job_id': 'existing-job', 'job_token': 'private'}
        with patch.object(fleet, 'request', return_value=b'{"state":"running"}') as request:
            self.assertEqual(worker.poll(self.task, receipt, 100), 'running')
        self.assertEqual(request.call_args.args[:2], ('https://replacement.example', '/v1/jobs/existing-job'))
        self.assertEqual(request.call_args.kwargs['headers'], {'Authorization': 'Bearer private'})
        self.assertEqual(receipt['base'], 'https://retired.example')
        self.assertEqual((self.work / 'order.json').read_bytes(), before)

    def test_unapproved_receipt_never_sends_token(self):
        worker = fleet.Fleet(self.work)
        receipt = {'server': 'new', 'base': 'https://unapproved.example',
                   'digest': self.task['episodeSha256'], 'job_id': 'job', 'job_token': 'private'}
        with patch.object(fleet, 'request') as request:
            with self.assertRaises(ValueError): worker.poll(self.task, receipt, 100)
        request.assert_not_called()

    def test_uncertain_post_preserves_client_and_idempotency(self):
        pending = {'base': 'https://retired.example', 'server': 'new',
                   'digest': self.task['episodeSha256'], 'cookie': 'podcast_client=unchanged',
                   'idempotencyKey': 'same-key', 'attempts': 1, 'state': 'uncertain', 'retryAt': 0}
        fleet.save(self.work / 'tasks/test/submission.local.json', pending)
        worker = fleet.Fleet(self.work)
        with patch.object(fleet, 'inspect_server', return_value={'jobs': {}, 'max_queue': 32}), \
                patch.object(fleet, 'request', return_value=b'{"job_id":"job","job_token":"private"}') as request:
            worker.submit(self.task, self.servers[0], worker.check_task(self.task), 100)
        self.assertEqual(request.call_args.args[0], 'https://replacement.example')
        self.assertEqual(request.call_args.args[3], {'Cookie': 'podcast_client=unchanged', 'Idempotency-Key': 'same-key'})
        receipt = fleet.read(self.work / 'tasks/test/receipt.local.json')
        self.assertEqual(receipt['base'], 'https://retired.example')
        self.assertEqual(receipt['transportBase'], 'https://replacement.example')

    def test_rate_ledger_not_reset_by_endpoint_change(self):
        fleet.save(self.work / 'state/submission.json', {'new': [99] * 6})
        worker = fleet.Fleet(self.work)
        with patch.object(fleet, 'request', return_value=b'{}') as request, \
                patch.object(fleet, 'inspect_server', return_value={'jobs': {}, 'max_queue': 32}):
            with self.assertRaisesRegex(ValueError, 'rate budget'):
                worker.submit(self.task, self.servers[0], worker.check_task(self.task), 100)
        self.assertTrue(all(call.args[1] != '/v1/jobs' for call in request.call_args_list))
        self.assertEqual(worker.history['new'], [99] * 6)

    def test_reject_unbound_insecure_or_cross_server_overrides(self):
        for key, value in [('originalBase', 'https://different.example'), ('approvedBy', 'response'),
                           ('endpoint', 'http://plain.example'), ('endpoint', 'https://old.example/podcast'),
                           ('endpoint', 'https://name:password@replacement.example'),
                           ('endpoint', 'https://replacement.example?token=bad')]:
            data = json.loads(json.dumps(self.override))
            data['servers']['new'][key] = value
            fleet.save(self.work / 'endpoints.local.json', data)
            with self.subTest(key=key, value=value), self.assertRaises(ValueError): fleet.Fleet(self.work)

    def test_reject_nonprivate_or_symlink_configuration(self):
        path = self.work / 'endpoints.local.json'
        path.chmod(0o644)
        with self.assertRaises(ValueError): fleet.Fleet(self.work)
        path.chmod(0o600)
        path.rename(self.work / 'actual.json')
        path.symlink_to(self.work / 'actual.json')
        with self.assertRaises(ValueError): fleet.Fleet(self.work)

    def test_priority_does_not_rewrite_logical_order(self):
        order = fleet.read(self.work / 'order.json')
        order['tasks'].append({**self.task, 'id': 'repair', 'batchFolder': str(self.work / 'repair')})
        fleet.save(self.work / 'order.json', order)
        fleet.save(self.work / 'priority.local.json', {'version': 1, 'tasks': ['repair']})
        before = (self.work / 'order.json').read_bytes()
        worker = fleet.Fleet(self.work)
        self.assertEqual([task['id'] for task in worker.dispatch_tasks()], ['repair', 'test'])
        self.assertEqual([task['id'] for task in worker.order['tasks']], ['test', 'repair'])
        self.assertEqual((self.work / 'order.json').read_bytes(), before)

    def test_unknown_or_duplicate_priority_is_rejected(self):
        for ids in [['missing'], ['test', 'test']]:
            fleet.save(self.work / 'priority.local.json', {'version': 1, 'tasks': ids})
            with self.assertRaises(ValueError): fleet.Fleet(self.work)


if __name__ == '__main__':
    unittest.main()
