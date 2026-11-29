import importlib.util
import json
import sys
import unittest
from pathlib import Path

tests = Path(__file__).resolve().parent
sys.path.insert(0, str(tests.parent / 'scripts'))
spec = importlib.util.spec_from_file_location('proposal_fixture', tests / 'podcastNewLessonFleetProposal_test.py')
fixture = importlib.util.module_from_spec(spec); spec.loader.exec_module(fixture)
spec = importlib.util.spec_from_file_location('binding_tool', tests.parent / 'scripts/create-new-lesson-binding.py')
binding = importlib.util.module_from_spec(spec); spec.loader.exec_module(binding)


class BindingTest(unittest.TestCase):
    write_order = fixture.ProposalTest.write_order
    propose = fixture.ProposalTest.propose
    tearDown = fixture.ProposalTest.tearDown

    def setUp(self):
        fixture.ProposalTest.setUp(self)
        task = self.propose()['tasks'][0]
        self.task_id = task['id']; self.order['tasks'] = [task]; self.write_order()
        prep = json.loads(self.prep.read_text()); row = prep['batches'][0]
        mapping = json.loads((self.folder / 'mapping.json').read_text())[0]
        choice = {'id': row['id'], 'reviewed': True, 'reviewerId': row['reviewerId'],
                  'reviewArtifact': row['reviewArtifact'], 'reviewArtifactSha256': row['reviewArtifactSha256'],
                  'sourceSha256': mapping['sourceSha256'], 'scriptSha256': mapping['scriptSha256']}
        self.selection = self.prep.parent / 'selection.json'
        self.selection.write_text(json.dumps({'language': 'de', 'bestOf': 8, 'requested': 1, 'paths': [choice]}))
        self.directory = self.work / 'tasks' / self.task_id; self.directory.mkdir()
        self.receipt = {'server': 'new', 'base': 'https://example.com', 'job_id': 'job-1', 'job_token': 'secret-token', 'digest': task['episodeSha256']}
        self.receipt_path = self.directory / 'receipt.local.json'; self.receipt_path.write_text(json.dumps(self.receipt))
        episode = json.loads((self.folder / 'episode.json').read_text())
        report = {'job': {'state': 'completed'}, 'script': episode, 'timeline': [
            {'turn': i, 'text': t['text'], 'start_s': i * 2, 'end_s': i * 2 + 1}
            for i, t in enumerate(episode['turns']) if t['type'] == 'speech']}
        for directory in (self.folder, self.directory):
            (directory / 'original.mp3').write_bytes(b'synthetic audio')
            (directory / 'report.json').write_text(json.dumps(report))
        manifest = {'audioSha256': binding.bridge.sha(self.folder / 'original.mp3'), 'reportSha256': binding.bridge.sha(self.folder / 'report.json')}
        self.manifest = self.directory / 'materialized.json'; self.manifest.write_text(json.dumps(manifest))
        (self.directory / 'materialization.local.json').write_text(json.dumps({**manifest, 'base': self.receipt['base'], 'job_id': 'job-1'}))
        self.pins = {'orderSha256': binding.bridge.sha(self.work / 'order.json'), 'receiptSha256': binding.bridge.sha(self.receipt_path),
                     'materializedSha256': binding.bridge.sha(self.manifest), 'preparationSha256': binding.bridge.sha(self.prep),
                     'selectionSha256': binding.bridge.sha(self.selection)}

    def make(self): return binding.build(self.work, self.task_id, self.prep, self.selection, self.pins, self.repos)

    def test_transition(self):
        result = self.make()
        self.assertEqual(result['materializedPath'], str(self.manifest))
        self.assertFalse(result['releaseApproved'])
        self.assertNotIn('secret-token', json.dumps(result))

    def test_unrelated_registry_and_selection_do_not_block_inflight(self):
        expected = self.make()
        selection = json.loads(self.selection.read_text())
        selection['paths'].append({'id': 'a/b/other'}); selection['requested'] = 2
        self.selection.write_text(json.dumps(selection)); self.pins['selectionSha256'] = binding.bridge.sha(self.selection)
        for i, repo in enumerate(self.repos):
            path = repo / 'docs/podcast-rollout-de.json'; data = json.loads(path.read_text())
            data['counts'] = {'published': 90 + i}
            data['paths'].append({'id': 'a/b/other', 'status': 'published' if i else 'script-ready'})
            path.write_text(json.dumps(data))
        result = self.make()
        self.assertEqual(result['registryEntrySha256'], expected['registryEntrySha256'])

    def test_selected_registry_change_still_blocks_inflight(self):
        for repo in self.repos:
            path = repo / 'docs/podcast-rollout-de.json'; data = json.loads(path.read_text())
            data['paths'][0]['scope'] = 'foreign'; path.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'Selected registry entry changed'): self.make()

    def test_pinned_mutations(self):
        for path in (self.work / 'order.json', self.receipt_path, self.manifest, self.selection, self.prep):
            old = path.read_bytes(); path.write_bytes(old + b' ')
            with self.assertRaises(ValueError): self.make()
            path.write_bytes(old)
        (self.folder / 'mapping.json').write_text('[]')
        with self.assertRaises(ValueError): self.make()

    def test_foreign_receipts_and_duplicate(self):
        altered = dict(self.receipt, base='https://foreign.example')
        self.receipt_path.write_text(json.dumps(altered))
        self.pins['receiptSha256'] = binding.bridge.sha(self.receipt_path)
        with self.assertRaises(ValueError): self.make()
        self.receipt_path.write_text(json.dumps(self.receipt))
        self.pins['receiptSha256'] = binding.bridge.sha(self.receipt_path)
        (self.folder / 'receipt.local.json').write_text(json.dumps({'base': 'https://other', 'job_id': 'other', 'job_token': 'x'}))
        with self.assertRaises(ValueError): self.make()
        (self.folder / 'receipt.local.json').unlink()
        other = self.work / 'tasks' / 'other'; other.mkdir()
        (other / 'receipt.local.json').write_text(json.dumps(self.receipt))
        with self.assertRaises(ValueError): self.make()

    def make_append_snapshot(self):
        other = {'id':'older', 'kind':'retake', 'batchFolder':str(self.work/'older-batch'), 'episodeSha256':'a'*64}
        self.order['tasks'].append(other); self.write_order()
        older_dir=self.work/'tasks/older'; older_dir.mkdir()
        old_receipt=older_dir/'receipt.local.json'; old_receipt.write_text(json.dumps({'digest':'a'*64})); old_receipt.chmod(0o600)
        snapshot=self.prep.parent/'order-snapshot.json'; snapshot.write_bytes((self.work/'order.json').read_bytes()); snapshot.chmod(0o600)
        self.pins['orderSha256']=binding.bridge.sha(snapshot)
        receipts=self.prep.parent/'receipt-snapshot.json'
        receipts.write_text(json.dumps({'schema':'fleet-receipt-snapshot-v1','orderSha256':self.pins['orderSha256'],
                                        'receipts':{self.task_id:binding.bridge.sha(self.receipt_path),'older':binding.bridge.sha(old_receipt)}}))
        receipts.chmod(0o600)
        self.pins.update(orderSnapshotPath=str(snapshot),receiptSnapshotPath=str(receipts),receiptSnapshotSha256=binding.bridge.sha(receipts))
        return snapshot,receipts,old_receipt

    def test_append_only_preserves_existing_binding(self):
        self.make_append_snapshot(); before=self.make()
        self.order['tasks'].append({'id':'new','kind':'lesson','batchFolder':str(self.work/'new-batch'),'episodeSha256':'b'*64})
        self.write_order(); self.assertEqual(before,self.make())

    def test_capture_requires_current_pinned_order_and_records_missing_receipts(self):
        self.order['tasks'].append({'id':'not-yet-submitted','kind':'lesson','batchFolder':str(self.work/'not-yet'), 'episodeSha256':'b'*64})
        self.write_order(); current=binding.bridge.sha(self.work/'order.json')
        original,receipts=binding.capture_order_snapshot(self.work,current)
        self.assertEqual(original,(self.work/'order.json').read_bytes())
        self.assertEqual(receipts['receipts'][self.task_id],binding.bridge.sha(self.receipt_path))
        self.assertIsNone(receipts['receipts']['not-yet-submitted'])
        with self.assertRaises(ValueError):binding.capture_order_snapshot(self.work,'0'*64)

    def test_partial_snapshot_pins_fail_closed(self):
        self.pins['orderSnapshotPath']=str(self.prep.parent/'missing')
        with self.assertRaises(ValueError):self.make()

    def test_absent_old_receipt_must_remain_absent(self):
        snapshot,receipts,old_receipt=self.make_append_snapshot()
        old_receipt.unlink()
        data=json.loads(receipts.read_text());data['receipts']['older']=None
        receipts.write_text(json.dumps(data));self.pins['receiptSnapshotSha256']=binding.bridge.sha(receipts)
        self.make()
        old_receipt.write_text(json.dumps({'digest':'a'*64}))
        with self.assertRaises(ValueError):self.make()

    def test_v2_new_receipts_must_match_the_same_snapshotted_task_and_server(self):
        snapshot,receipts,old_receipt=self.make_append_snapshot()
        old_receipt.unlink()
        data=json.loads(receipts.read_text());data['schema']='fleet-receipt-snapshot-v2';data['receipts']['older']=None
        receipts.write_text(json.dumps(data));self.pins['receiptSnapshotSha256']=binding.bridge.sha(receipts)
        before=self.make()
        valid={'server':'new','base':'https://example.com','digest':'a'*64,'job_id':'later-job','job_token':'test-only'}
        old_receipt.write_text(json.dumps(valid))
        self.assertEqual(before,self.make())
        for field,value in [('server','unknown'),('base','https://wrong.example'),('digest','b'*64),('job_id','../bad'),('job_token','')]:
            old_receipt.write_text(json.dumps({**valid,field:value}))
            with self.subTest(field=field),self.assertRaises(ValueError):self.make()
        old_receipt.write_text(json.dumps(valid))
        self.receipt_path.write_text(json.dumps({**self.receipt,'job_id':'changed-existing'}))
        with self.assertRaises(ValueError):self.make()

    def test_append_adversarial_changes_rejected(self):
        snapshot,receipts,old_receipt=self.make_append_snapshot(); self.make()
        baseline=json.loads((self.work/'order.json').read_text())
        mutations=[]
        changed=json.loads(json.dumps(baseline));changed['tasks'][0]['kind']='retake';mutations.append(changed)
        changed=json.loads(json.dumps(baseline));changed['tasks'].reverse();mutations.append(changed)
        changed=json.loads(json.dumps(baseline));changed['tasks'].pop();mutations.append(changed)
        changed=json.loads(json.dumps(baseline));changed['servers'][0]['initialWeight']=2;mutations.append(changed)
        changed=json.loads(json.dumps(baseline));changed['tasks'].append(dict(changed['tasks'][0]));mutations.append(changed)
        changed=json.loads(json.dumps(baseline));changed['tasks'].append({'id':'new','kind':'lesson','batchFolder':'/elsewhere','episodeSha256':baseline['tasks'][0]['episodeSha256']});mutations.append(changed)
        changed=json.loads(json.dumps(baseline));changed['tasks'].append({'id':'new','kind':'lesson','batchFolder':baseline['tasks'][0]['batchFolder']+'/../'+Path(baseline['tasks'][0]['batchFolder']).name,'episodeSha256':'b'*64});mutations.append(changed)
        for changed in mutations:
            (self.work/'order.json').write_text(json.dumps(changed))
            with self.assertRaises(ValueError): self.make()
        (self.work/'order.json').write_text(json.dumps(baseline))
        old_receipt.write_text('{"digest":"changed"}')
        with self.assertRaises(ValueError): self.make()
        old_receipt.write_text(json.dumps({'digest':'a'*64}))
        snapshot.write_bytes(snapshot.read_bytes()+b' ')
        with self.assertRaises(ValueError): self.make()


if __name__ == '__main__': unittest.main()
