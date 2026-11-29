import importlib.util
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave
from types import SimpleNamespace

scripts = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(scripts))
spec = importlib.util.spec_from_file_location('splice_preflight', scripts / 'preflight-new-lesson-splice.py')
tool = importlib.util.module_from_spec(spec); spec.loader.exec_module(tool)


class SplicePreflightTest(unittest.TestCase):
    def test_schall_pronoun_requires_exact_original_predecessor_and_decision(self):
        binding='0bbc5d113e977497d3acfadf32d24105e6b7be9bf089f0a70f8f41c680408c3c'
        episode={'turns':[{'type':'speech','speaker':'host','text':tool.SCHALL_PREVIOUS},
                          {'type':'speech','speaker':'guest','text':tool.SCHALL_BEFORE}]}
        prev={'turn':0,'origin':'original','text':tool.SCHALL_PREVIOUS,'speaker':'host',
              'clipSha256':'d62ce7b788a1c86066c8eb8ea748f44cf382321e461d373214ec7ebbaf01cda8',
              'decision':{'decisionSha256':'568f56a3f6ea83a30f729139a9d8056066e347c5bf0b15e2a1c9b8d32c567e5b',
                          'decisionProofSha256':'c198425536b3503eef6cb8c61d32eee5f0ff1cd6f741926a295660d2f5af9572'}}
        item={'turn':1,'origin':'retake','text':tool.SCHALL_CONTEXT_REVISION,'speaker':'guest','revision':{'artifactSha256':'a'*64}}
        checked={'clips':[prev,item]};tool.check_revision_context(episode,checked,binding)
        for what in ('clip','proof','decision','origin','order','speaker','binding','previous'):
            ep=copy.deepcopy(episode);c=copy.deepcopy(checked);pin=binding
            if what=='clip':c['clips'][0]['clipSha256']='a'*64
            if what=='proof':c['clips'][0]['decision']['decisionProofSha256']='a'*64
            if what=='decision':c['clips'][0]['decision']['decisionSha256']='a'*64
            if what=='origin':c['clips'][0]['origin']='retake'
            if what=='order':c['clips'].reverse()
            if what=='speaker':c['clips'][0]['speaker']='guest'
            if what=='binding':pin='b'*64
            if what=='previous':ep['turns'][0]['text']='Ein anderer Vorgänger.'
            with self.subTest(what=what),self.assertRaises(ValueError):tool.check_revision_context(ep,c,pin)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.batch = self.root / 'batch'; self.batch.mkdir()
        for n in ('episode.json', 'mapping.json', 'materialized.json', 'report.json'):
            (self.batch / n).write_text('{}')
        with wave.open(str(self.batch / 'original.mp3'), 'wb') as w:
            w.setparams((1, 2, 16000, 0, 'NONE', 'not compressed')); w.writeframes(b'\0\0' * 16000)
        self.binding = {'lessonId': 'a/b/c'}
        self.binding_path = self.root / 'binding.json'; self.binding_path.write_text(json.dumps(self.binding))
        self.pins = self.root / 'pins.json'; self.pins.write_text('{}')
        self.selection = self.root / 'selection.json'; self.selection.write_text('{}')
        self.text = 'Eine kurze Aussage ist hier für den Test geschrieben.'
        self.episode = {'turns': [{'type': 'speech', 'speaker': 'host', 'text': self.text}]}
        self.timeline = [{'turn': 0, 'text': self.text, 'start_s': 0, 'end_s': 1}]
        self.clip = self.root / 'turn-0000.wav'
        tool.review.fleet.command(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1', '-ss', '0', '-t', '1',
            '-i', str(self.batch / 'original.mp3'), '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', str(self.clip)])
        words = [{'word': w, 'start': i * .1, 'end': i * .1 + .08} for i, w in enumerate(self.text.split())]
        self.row = {'turn': 0, 'text': self.text, 'clipSha256': tool.digest(self.clip), 'passed': True,
                    'whisperWords': words, 'parakeetWords': words}
        self.segment = self.root / 'segment.json'
        self.result = {'schema': 'new-lesson-segment-review-v1', 'passed': False, 'binding': self.binding,
                       'bindingSha256': tool.digest(self.binding_path),
                       'inputs': {n: tool.digest(p) for n, p in tool.review.input_paths(self.batch, self.binding).items()}, 'turns': [self.row]}
        self.choices = self.root / 'choices.json'
        self.choice = {'origin': 'original', 'sourceTurn': 0, 'text': self.text, 'speaker': 'host', 'clipSha256': self.row['clipSha256']}
        self.save()

    def tearDown(self): self.tmp.cleanup()
    def save(self):
        self.segment.write_text(json.dumps(self.result)); self.choices.write_text(json.dumps({'contributions': [self.choice]}))
    def check(self):
        with patch.object(tool.binding_builder, 'build', return_value=self.binding), \
             patch.object(tool.review, 'validate', return_value=(self.episode, self.timeline)), patch.object(tool, 'PRIVATE', self.root):
            return tool.check(self.batch, self.binding_path, self.segment, self.choices, self.root / 'fleet', 'task', self.pins, self.selection, ())

    def test_exact_original_preflight_does_not_render(self):
        result = self.check(); self.assertFalse(result['rendered']); self.assertFalse(result['adoptionAllowed'])
        self.assertEqual(result['clips'][0]['clipSha256'], self.row['clipSha256'])

    def test_retake_missing_decision_or_bad_speaker_blocked(self):
        self.choice['origin'] = 'retake'; self.save()
        with self.assertRaisesRegex(ValueError, 'only failed'): self.check()
        self.choice['origin'] = 'original'; self.choice['speaker'] = 'guest'; self.save()
        with self.assertRaisesRegex(ValueError, 'speaker'): self.check()
        self.choice['speaker'] = 'host'; self.row['passed'] = False; self.save()
        with self.assertRaisesRegex(ValueError, 'decision'): self.check()

    def test_changed_clip_or_mismatched_asr_blocked(self):
        self.clip.write_bytes(b'bad')
        with self.assertRaisesRegex(ValueError, 'clip identity'): self.check()
        self.row['clipSha256'] = tool.digest(self.clip); self.choice['clipSha256'] = self.row['clipSha256']; self.save()
        with self.assertRaisesRegex(ValueError, 'audio slice'): self.check()

    def test_duplicate_or_missing_originals_blocked(self):
        self.choices.write_text(json.dumps({'contributions': [self.choice, self.choice]}))
        with self.assertRaisesRegex(ValueError, 'Missing, duplicate'): self.check()

    def test_failed_original_needs_its_exact_individual_proof(self):
        self.row['passed'] = False
        decision, proof = self.root / 'decision.json', self.root / 'decision-proof.json'
        decision.write_text(json.dumps({'turn': 0})); decision.chmod(0o600)
        decision_sha = tool.digest(decision)
        proof.write_text(json.dumps({'diagnosticPassed': True, 'decisionSha256': decision_sha})); proof.chmod(0o600)
        self.choice.update(decisionPath=str(decision), decisionSha256=decision_sha,
                           decisionProofPath=str(proof), decisionProofSha256=tool.digest(proof))
        self.save()
        with patch.object(tool.original, 'verify', return_value={'diagnosticPassed': True}):
            self.assertFalse(self.check()['releaseApproved'])
            proof.write_text('{}')
            with self.assertRaisesRegex(ValueError, 'decision'): self.check()
            self.choice['decisionProofSha256'] = tool.digest(proof); self.save()
            with self.assertRaisesRegex(ValueError, 'does not reconstruct'): self.check()

    def test_retake_must_bind_same_source_and_speaker(self):
        self.row['passed'] = False; self.choice['origin'] = 'retake'
        config = {'original_batch': str(self.batch), 'original_binding': str(self.binding_path), 'original_segment': str(self.segment),
                  'retake_selection': str(self.selection), 'source_fleet_work': str(self.root / 'fleet'), 'source_pins': str(self.pins),
                  'source_selection': str(self.selection), 'retake_batch': str(self.root / 'retake'), 'retake_fleet_work': str(self.root / 'fleet'),
                  'retake_manifest': str(self.root / 'manifest'), 'retake_pins': str(self.pins), 'model_baseline': str(self.root / 'model'),
                  'source_task_id': 'task', 'retake_task_id': 'retake', 'retake_pins_sha256': 'a' * 64, 'model_baseline_sha256': 'b' * 64}
        conf = self.root / 'args.json'; conf.write_text(json.dumps(config)); conf.chmod(0o600)
        summary = self.root / 'retake-review.json'; summary.write_text('{}'); summary.chmod(0o600)
        self.choice.update(retakeArgsPath=str(conf), retakeArgsSha256=tool.digest(conf), retakeReviewPath=str(summary), retakeReviewSha256=tool.digest(summary))
        self.save()
        verified = {'sourceLessonId': 'a/b/c', 'sourceBindingSha256': tool.digest(self.binding_path),
                    'sourceSegmentReviewSha256': tool.digest(self.segment), 'beforeText': self.text, 'replacementText': self.text,
                    'editorialRevision': None, 'chunks': [{'speaker': 'host', 'text': self.text}]}
        with patch.object(tool.retake_evidence, 'verify', return_value=verified):
            result = self.check(); self.assertEqual(result['clips'][0]['origin'], 'retake')
            verified['chunks'][0]['speaker'] = 'guest'
            with self.assertRaisesRegex(ValueError, 'speaker'): self.check()

    def test_review_rerun_bridge_requires_same_recording_text_and_exact_clip(self):
        old_binding_path = self.root / 'old-binding.json'; old_segment_path = self.root / 'old-segment.json'
        old_binding = {**self.binding, 'orderSha256': 'older-bookkeeping-only'}
        old_binding_path.write_text(json.dumps(old_binding))
        old_segment = {**self.result, 'binding': old_binding, 'bindingSha256': tool.digest(old_binding_path)}
        old_segment_path.write_text(json.dumps(old_segment))
        args = SimpleNamespace(original_binding=old_binding_path, original_segment=old_segment_path)
        bridge = tool.source_review_bridge(args, self.binding, self.result, self.row, 0)
        self.assertEqual(bridge['sourceClipSha256'], self.row['clipSha256'])
        self.assertEqual(bridge['basis'], 'same-immutable-recording-and-exact-source-clip')
        bad = copy.deepcopy(old_segment); bad['inputs']['report.json'] = 'different-report'
        old_segment_path.write_text(json.dumps(bad))
        with self.assertRaisesRegex(ValueError, 'same immutable recording'):
            tool.source_review_bridge(args, self.binding, self.result, self.row, 0)
        old_segment_path.write_text(json.dumps(old_segment))
        old_binding_path.write_text(json.dumps({**old_binding, 'scriptSha256': 'changed-content'}))
        with self.assertRaises(ValueError): tool.source_review_bridge(args, self.binding, self.result, self.row, 0)
        old_binding_path.write_text(json.dumps(old_binding))
        bad = copy.deepcopy(old_segment); bad['turns'][0]['clipSha256'] = 'different-actual-interval'
        old_segment_path.write_text(json.dumps(bad))
        with self.assertRaisesRegex(ValueError, 'different actual source clip'):
            tool.source_review_bridge(args, self.binding, self.result, self.row, 0)


if __name__ == '__main__': unittest.main()
