import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

scripts = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(scripts))
spec = importlib.util.spec_from_file_location('live_asr', scripts / 'diagnose-new-lesson-live-asr.py')
live = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live)


class LiveAsrTest(unittest.TestCase):
    def test_candidate_real_private_io_and_patch_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); batch = root / 'batch'; batch.mkdir()
            repos = [root / 'one', root / 'two']; source = 'learning-paths/a/b/01.json'
            lesson = {'key': 'c', 'title': {'de': 'Titel'}, 'screens': [{'key': 'one'}]}
            for repo in repos:
                p = repo / source; p.parent.mkdir(parents=True); p.write_text(json.dumps(lesson, ensure_ascii=False, indent=2) + '\n')
            source_before = (repos[0] / source).read_bytes()
            (batch / 'mapping.json').write_text(json.dumps([{'key': 'c', 'title': 'Titel', 'sourceFile': source}]))
            (batch / 'episode.json').write_text(json.dumps({'turns': [{'type': 'speech', 'speaker': 'host', 'text': 'Nicht drei.'},
                {'type': 'pause', 'duration_ms': 2000}, {'type': 'speech', 'speaker': 'guest', 'text': 'Vier Katzen.'}]}))
            with wave.open(str(batch / 'original.mp3'), 'wb') as audio:
                audio.setparams((1, 2, 16000, 0, 'NONE', 'not compressed')); audio.writeframes(b'\x00\x00' * 16000)
            binding = root / 'binding.json'; binding.write_text('{}')
            self.prior['audioSha256'] = live.stage.digest(batch / 'original.mp3')
            result = self.run_diagnostic(lambda _: (self.words, self.words))
            provenance = {'lessonId': 'a/b/c', 'taskId': 'task', 'sourceSha256': live.stage.digest(repos[0] / source),
                          'scriptSha256': 'a' * 64, 'selectionSha256': 'b' * 64, 'reviewArtifactSha256': 'c' * 64}
            output = root / 'candidate'
            candidate = live.write_candidate(output, batch, provenance, result, 'd' * 64, binding, repos)
            self.assertFalse(candidate['releaseApproved'])
            self.assertFalse((output / 'candidate.json').exists())
            self.assertEqual(source_before, (repos[0] / source).read_bytes())
            self.assertEqual(source_before, (repos[1] / source).read_bytes())
            for name, expected in candidate['artifacts'].items(): self.assertEqual(live.stage.digest(output / name), expected)
            self.assertEqual((output / 'metadata.patch').read_text().count('*** Update File:'), 2)
            transcript = next(output.glob('*.txt')).read_text()
            self.assertIn('Stimme 1: Nicht drei.', transcript)
            self.assertIn('Stimme 2: Vier Katzen.', transcript)
            self.assertIn('[Denkpause: 2 Sekunden]', transcript)
            with self.assertRaises(FileExistsError): live.write_candidate(output, batch, provenance, result, 'd' * 64, binding, repos)
            with self.assertRaises(ValueError): self.run_diagnostic(lambda _: (self.words, self.words[1:]))
            result['audioSha256'] = 'f' * 64
            with self.assertRaises(ValueError): live.write_candidate(root / 'bad', batch, provenance, result, 'd' * 64, binding, repos)
            self.assertFalse((root / 'bad').exists())

    def test_provenance_must_rebuild_exactly(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); batch = root / 'batch'; batch.mkdir()
            (root / 'order.json').write_text(json.dumps({'tasks': [{'id': 'task', 'batchFolder': str(batch)}]}))
            pins, binding = root / 'pins.json', root / 'binding.json'
            pins.write_text('{}'); binding.write_text(json.dumps({'releaseApproved': False, 'lessonId': 'a/b/c'}))
            with patch.object(live.binding_builder, 'build', return_value={'releaseApproved': False, 'lessonId': 'a/b/c'}):
                self.assertEqual(live.verify_provenance(root, 'task', root / 'preparation.json', root / 'selection.json', pins, binding, batch, ())['lessonId'], 'a/b/c')
            with patch.object(live.binding_builder, 'build', return_value={'releaseApproved': False, 'lessonId': 'other'}):
                with self.assertRaisesRegex(ValueError, 'rebuilt'): live.verify_provenance(root, 'task', root / 'preparation.json', root / 'selection.json', pins, binding, batch, ())

    def test_baseline_pins_local_files_but_not_origin(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); model = root / 'model'; model.mkdir(); (model / 'weights').write_bytes(b'initial')
            baseline = root / 'baseline.json'
            baseline.write_text(json.dumps({'schema': 'local-model-fingerprint-v1', 'originAuthenticated': False,
                                            'files': live.fingerprint([], (model,))}))
            expected = live.stage.digest(baseline)
            live.verify_model_baseline(baseline, expected, (model,))
            (model / 'weights').write_bytes(b'changed')
            with self.assertRaises(ValueError): live.verify_model_baseline(baseline, expected, (model,))
            with self.assertRaises(ValueError): live.verify_model_baseline(baseline, '0' * 64, (model,))

    def test_concurrent_append_keeps_snapshot_but_old_task_change_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);work=root/'fleet';(work/'tasks/task').mkdir(parents=True)
            order={'version':1,'language':'de','bestOf':8,'servers':[
                {'id':'new','base':'https://example.com','initialWeight':1},
                {'id':'old','base':'https://example.org','initialWeight':1}],
                'tasks':[{'id':'task','kind':'lesson','batchFolder':str(root/'one'),'episodeSha256':'a'*64}]}
            current=work/'order.json';current.write_text(json.dumps(order))
            receipt=work/'tasks/task/receipt.local.json';receipt.write_text('{}')
            snapshot=root/'order.json';snapshot.write_bytes(current.read_bytes());snapshot.chmod(0o600)
            receipts=root/'receipts.json';receipts.write_text(json.dumps({'schema':'fleet-receipt-snapshot-v1',
                'orderSha256':live.stage.digest(snapshot),'receipts':{'task':live.stage.digest(receipt)}}));receipts.chmod(0o600)
            pins={'orderSha256':live.stage.digest(snapshot),'orderSnapshotPath':str(snapshot),
                  'receiptSnapshotPath':str(receipts),'receiptSnapshotSha256':live.stage.digest(receipts)}
            paths=live.order_evidence_paths(work,pins)
            original=live.fingerprint(paths,())
            def append_during_snapshot(*args):
                order['tasks'].append({'id':'next','kind':'lesson','batchFolder':str(root/'two'),'episodeSha256':'b'*64})
                current.write_text(json.dumps(order));return original
            with patch.object(live,'fingerprint',side_effect=append_during_snapshot):
                self.assertEqual(live.checked_fingerprint(paths,(),work,pins),original)
            def tamper_during_snapshot(*args):
                order['tasks'][0]['episodeSha256']='c'*64;current.write_text(json.dumps(order));return original
            with patch.object(live,'fingerprint',side_effect=tamper_during_snapshot):
                with self.assertRaises(ValueError):live.checked_fingerprint(paths,(),work,pins)

    def test_scoped_registry_tolerates_foreign_churn_but_not_selected_change(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);repos=[root/'one',root/'two']
            entry={'id':'a/b/c','source':'learning-paths/a/c.json','plannedScript':'podcast-scripts/a/c.json','status':'ready'}
            for repo in repos:
                path=repo/'docs/podcast-rollout-de.json';path.parent.mkdir(parents=True)
                path.write_text(json.dumps({'language':'de','bestOf':8,'paths':[entry]}))
            expected=live.binding_builder.prepare.registry_entry(repos,'a/b/c')[1]
            scope=live.registry_scope({'lessonId':'a/b/c','registryEntrySha256':expected},repos)
            self.assertEqual(live.registry_evidence_paths(scope,repos),[])
            with patch.object(live.binding_builder,'validate_order_snapshot'):
                initial=live.checked_fingerprint([],(),root,{},scope)
                path=repos[0]/'docs/podcast-rollout-de.json';data=json.loads(path.read_text())
                data['paths'][0]['status']='published';data['paths'].append({'id':'unrelated'});path.write_text(json.dumps(data))
                self.assertEqual(live.checked_fingerprint([],(),root,{},scope),initial)
                data['paths'][0]['source']='learning-paths/changed.json';path.write_text(json.dumps(data))
                with self.assertRaises(ValueError):live.checked_fingerprint([],(),root,{},scope)
            self.assertEqual(len(live.registry_evidence_paths(None,repos)),2)

    def setUp(self):
        self.episode = {'turns': [{'type': 'speech'}]}
        self.timeline = [{'turn': 0, 'start_s': .2, 'end_s': 1., 'text': 'nicht drei'}]
        self.words = [{'word': 'nicht', 'start': .3, 'end': .5}, {'word': 'drei', 'start': .6, 'end': .8}]
        self.quiet = [[0., .2], [1., 1.2]]
        self.prior = {'diagnosticConsistent': True, 'releaseApproved': False, 'audioSha256': 'a' * 64}

    def run_diagnostic(self, recognize, snapshot=lambda: {'audio': 'hash'}):
        with patch.object(live.stage, 'verify_whole_audit', return_value=self.prior), \
             patch.object(live.stage, 'read', return_value={}), \
             patch.object(live.stage.audit, 'check_segment', return_value=(self.episode, self.timeline, {}, [])), \
             patch.object(live.fleet, 'samples', return_value=[0] * 19200), \
             patch.object(live.fleet.cleanup, 'quiet_intervals', return_value=self.quiet):
            return live.diagnose('/private/batch', '/binding', '/turn', '/whole', '/selection', '/editorial', recognize, snapshot, ())

    def test_fresh_both_and_no_approval(self):
        result = self.run_diagnostic(lambda _: (self.words, self.words))
        self.assertTrue(result['diagnosticPassed'])
        self.assertFalse(result['releaseApproved'])

    def test_bad_second_asr_negation_or_tail_rejected(self):
        with self.assertRaises(ValueError): self.run_diagnostic(lambda _: (self.words, self.words[1:]))
        extra = self.words + [{'word': 'vier', 'start': 1.05, 'end': 1.1}]
        with self.assertRaises(ValueError): self.run_diagnostic(lambda _: (self.words, extra))

    def test_overlapping_words_rejected(self):
        bad = [self.words[0], {'word': 'drei', 'start': .4, 'end': .8}]
        with self.assertRaises(ValueError): self.run_diagnostic(lambda _: (self.words, bad))

    def test_mutation_rejected(self):
        snapshots = iter([{'audio': 'one'}, {'audio': 'two'}])
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.run_diagnostic(lambda _: (self.words, self.words), lambda: next(snapshots))


if __name__ == '__main__': unittest.main()
