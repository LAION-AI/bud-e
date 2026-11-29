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
spec = importlib.util.spec_from_file_location('candidate_verifier', scripts / 'verify-new-lesson-candidate.py')
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)
live = verifier.live


class CandidateVerifierTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.batch = self.root / 'batch'; self.batch.mkdir()
        self.repos = [self.root / 'one', self.root / 'two']
        self.source = 'learning-paths/a/b/01.json'; self.script = 'podcast-scripts/a/01.json'
        lesson = {'key': 'c', 'title': {'de': 'Titel'}, 'screens': [{'key': 'one'}]}
        for repo in self.repos:
            for name, value in ((self.source, lesson), (self.script, {'turns': []}), ('docs/podcast-rollout-de.json', {})):
                p = repo / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(json.dumps(value, indent=2) + '\n')
        mapping = {'key': 'c', 'title': 'Titel', 'sourceFile': self.source, 'script': self.script}
        (self.batch / 'mapping.json').write_text(json.dumps([mapping]))
        (self.batch / 'episode.json').write_text(json.dumps({'turns': [{'type': 'speech', 'speaker': 'host', 'text': 'Nicht drei.'}]}))
        (self.batch / 'report.json').write_text('{}'); (self.batch / 'materialized.json').write_text('{}')
        with wave.open(str(self.batch / 'original.mp3'), 'wb') as audio:
            audio.setparams((1, 2, 16000, 0, 'NONE', 'not compressed')); audio.writeframes(b'\x00\x00' * 16000)
        self.work = self.root / 'fleet'; taskdir = self.work / 'tasks' / 'task'; taskdir.mkdir(parents=True)
        for p in (self.work / 'order.json', taskdir / 'receipt.local.json', taskdir / 'materialization.local.json',
                  self.root / 'preparation.json', self.root / 'pins.json', self.root / 'binding.json', self.root / 'selection.json',
                  self.root / 'editorial.json', self.root / 'turn.json', self.root / 'whole.json', self.root / 'baseline.json'):
            p.write_text('{}'); p.chmod(0o600)
        self.order = {'version':1,'language':'de','bestOf':8,'servers':[
            {'id':'new','base':'https://example.com','initialWeight':1},
            {'id':'old','base':'https://example.org','initialWeight':1}],
            'tasks':[{'id':'task','kind':'lesson','batchFolder':str(self.batch),'episodeSha256':'a'*64}]}
        (self.work/'order.json').write_text(json.dumps(self.order))
        self.snapshot = self.root/'order-snapshot.json'; self.snapshot.write_bytes((self.work/'order.json').read_bytes()); self.snapshot.chmod(0o600)
        self.receipts = self.root/'receipt-snapshot.json'
        self.receipts.write_text(json.dumps({'schema':'fleet-receipt-snapshot-v1','orderSha256':live.stage.digest(self.snapshot),
                                             'receipts':{'task':live.stage.digest(taskdir/'receipt.local.json')}})); self.receipts.chmod(0o600)
        (self.root/'pins.json').write_text(json.dumps({'orderSha256':live.stage.digest(self.snapshot),
            'orderSnapshotPath':str(self.snapshot),'receiptSnapshotPath':str(self.receipts),'receiptSnapshotSha256':live.stage.digest(self.receipts)}))
        self.provenance = {'lessonId': 'a/b/c', 'taskId': 'task', 'sourceSha256': live.stage.digest(self.repos[0] / self.source),
                           'scriptSha256': 'a' * 64, 'selectionSha256': 'b' * 64, 'reviewArtifactSha256': 'c' * 64}
        self.diagnostic = {'audioSha256': live.stage.digest(self.batch / 'original.mp3'), 'diagnosticConsistent': True, 'releaseApproved': False}
        result = {'audioSha256': self.diagnostic['audioSha256'], 'freshWholeAudioAnalysis': {'wordCounts': [[2], [2]]}}
        self.candidate = self.root / 'candidate'
        self.record = live.write_candidate(self.candidate, self.batch, self.provenance, result, 'd' * 64, self.root / 'binding.json', self.repos)
        self.record.update(segmentReviewSha256=live.stage.digest(self.root / 'turn.json'), wholeAuditSha256=live.stage.digest(self.root / 'whole.json'), diagnosticPassed=True)
        self.manifest = self.candidate / 'candidate.json'; self.manifest.write_text(json.dumps(self.record)); self.manifest.chmod(0o600)
        self.sha = live.stage.digest(self.manifest)
        self.models = [self.root / 'whisper', self.root / 'parakeet']
        for p in self.models: p.mkdir(); (p / 'weights').write_bytes(b'model')

    def tearDown(self): self.tmp.cleanup()

    def check(self, sha=None):
        with patch.object(live, 'verify_provenance', return_value=self.provenance), \
             patch.object(live, 'verify_model_baseline'), \
             patch.object(live.stage, 'verify_whole_audit', return_value=self.diagnostic), \
             patch.object(live.stage.review, 'validate', return_value=({}, [])), \
             patch.object(live, 'WHISPER', self.models[0]), patch.object(live, 'PARAKEET', self.models[1]):
            return verifier.verify(self.manifest, sha or self.sha, self.batch, self.work, 'task', self.root / 'pins.json',
                self.root / 'binding.json', self.root / 'selection.json', self.root / 'editorial.json', self.root / 'turn.json',
                self.root / 'whole.json', self.root / 'baseline.json', 'd' * 64, self.repos)

    def test_valid_candidate_is_consistent_not_approved(self):
        result = self.check(); self.assertTrue(result['consistent']); self.assertFalse(result['releaseApproved'])

    def test_missing_or_changed_manifest(self):
        with self.assertRaises(ValueError): self.check('0' * 64)
        self.manifest.unlink()
        with self.assertRaises(ValueError): self.check()

    def test_changed_transcript_and_patch_fail_even_with_updated_hash(self):
        for artifact in (next(self.candidate.glob('*.txt')), self.candidate / 'metadata.patch'):
            original = artifact.read_bytes(); artifact.write_bytes(original + b'altered')
            self.record['artifacts'][artifact.name] = live.stage.digest(artifact)
            self.manifest.write_text(json.dumps(self.record)); self.manifest.chmod(0o600)
            with self.assertRaises(ValueError): self.check(live.stage.digest(self.manifest))
            artifact.write_bytes(original); self.record['artifacts'][artifact.name] = live.stage.digest(artifact)

    def test_unexpected_file_fails(self):
        (self.candidate / 'extra').write_text('x')
        with self.assertRaises(ValueError): self.check()

    def test_changed_source_or_missing_candidate_audio_fails(self):
        source = self.repos[1] / self.source
        source.write_text('{}')
        with self.assertRaises(ValueError): self.check()
        source.write_bytes((self.repos[0] / self.source).read_bytes())
        next(self.candidate.glob('*.mp3')).unlink()
        with self.assertRaises(ValueError): self.check()

    def test_append_accepted_but_old_task_server_and_receipt_changes_rejected(self):
        self.assertTrue(self.check()['consistent'])
        self.order['tasks'].append({'id':'next','kind':'lesson','batchFolder':str(self.root/'new-batch'),'episodeSha256':'b'*64})
        (self.work/'order.json').write_text(json.dumps(self.order)); self.assertTrue(self.check()['consistent'])
        self.order['tasks'][0]['kind']='retake'; (self.work/'order.json').write_text(json.dumps(self.order))
        with self.assertRaises(ValueError): self.check()
        self.order['tasks'][0]['kind']='lesson'; self.order['servers'][0]['initialWeight']=2
        (self.work/'order.json').write_text(json.dumps(self.order))
        with self.assertRaises(ValueError): self.check()
        self.order['servers'][0]['initialWeight']=1; (self.work/'order.json').write_text(json.dumps(self.order))
        (self.work/'tasks/task/receipt.local.json').write_text('{"changed":true}')
        with self.assertRaises(ValueError): self.check()


if __name__ == '__main__': unittest.main()
