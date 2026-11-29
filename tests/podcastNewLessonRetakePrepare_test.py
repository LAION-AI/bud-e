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
spec = importlib.util.spec_from_file_location('new_lesson_retakes', scripts / 'prepare-new-lesson-retakes.py')
tool = importlib.util.module_from_spec(spec); spec.loader.exec_module(tool)


class RetakePreparationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.batch = self.root / 'batch'; self.batch.mkdir()
        self.audio = self.batch / 'original.mp3'
        with wave.open(str(self.audio), 'wb') as w:
            w.setparams((1, 2, 16000, 0, 'NONE', 'not compressed')); w.writeframes(b'\0\0' * 16000)
        for name in ('episode.json', 'mapping.json', 'materialized.json', 'report.json'):
            (self.batch / name).write_text('{}')
        self.binding = {'schema': 'new-lesson-binding-v1', 'releaseApproved': False, 'lessonId': 'a/b/c', 'taskId': 'task'}
        self.binding_path = self.root / 'binding.json'; self.binding_path.write_text(json.dumps(self.binding))
        self.pins = self.root / 'pins.json'; self.pins.write_text('{}')
        self.source_selection = self.root / 'source-selection.json'; self.source_selection.write_text('{}')
        self.selection = self.root / 'selection.json'; self.selection.write_text(json.dumps({'turns': [{'turn': 0}]}))
        self.text = 'Die Zahl drei wird mit sich selbst zusammen addiert.'
        self.episode = {'speakers': {'host': 'reference_s1', 'guest': 'reference_s2'},
                        'turns': [{'type': 'speech', 'speaker': 'host', 'text': self.text, 'direction': 'warm', 'pause_after_ms': 400}]}
        self.timeline = [{'turn': 0, 'text': self.text, 'start_s': 0, 'end_s': 1}]
        self.clip = self.root / 'turn-0000.wav'
        tool.review.fleet.command(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1', '-ss', '0', '-t', '1', '-i', str(self.audio),
                                   '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', str(self.clip)])
        self.words = [{'word': w, 'start': i * .1, 'end': i * .1 + .08} for i, w in enumerate(self.text.split())]
        self.row = {'turn': 0, 'text': self.text, 'clipSha256': tool.digest(self.clip), 'passed': False,
                    'whisperWords': self.words, 'parakeetWords': self.words[:-1]}
        self.segment = self.root / 'results.json'
        self.result = {'schema': 'new-lesson-segment-review-v1', 'passed': False, 'segmentAsrPassed': False,
                       'binding': self.binding, 'bindingSha256': tool.digest(self.binding_path),
                       'inputs': {k: tool.digest(v) for k, v in tool.review.input_paths(self.batch, self.binding).items()}, 'turns': [self.row]}
        self.save_result()

    def tearDown(self): self.tmp.cleanup()
    def save_result(self): self.segment.write_text(json.dumps(self.result))
    def build(self):
        with patch.object(tool.binding_builder, 'build', return_value=self.binding), \
             patch.object(tool.review, 'validate', return_value=(self.episode, self.timeline)), patch.object(tool, 'PRIVATE', self.root):
            return tool.build(self.batch, self.binding_path, self.segment, self.selection, self.root / 'fleet', 'task', self.pins, self.source_selection, ())

    def test_exact_failed_turn_generates_only_retake_data(self):
        episode, mapping, proof = self.build()
        self.assertEqual(episode['turns'][0]['text'], self.text)
        self.assertEqual(mapping[0]['kind'], 'retake'); self.assertEqual(mapping[0]['sourceTurn'], 0)
        self.assertEqual(mapping[0]['reviewKind'], 'lesson-turn-retake')
        self.assertEqual(proof['reviewKind'], 'lesson-turn-retake')
        self.assertFalse(proof['adoptionAllowed']); self.assertTrue(proof['reviewRequired'])

    def test_duplicate_passed_false_claim_and_mismatch_rejected(self):
        self.selection.write_text(json.dumps({'turns': [{'turn': 0}, {'turn': 0}]}))
        with self.assertRaises(ValueError): self.build()
        self.selection.write_text(json.dumps({'turns': [{'turn': 0}]}))
        self.row['parakeetWords'] = self.words; self.save_result()
        with self.assertRaisesRegex(ValueError, 'actual ASR failure'): self.build()
        self.row['passed'] = True; self.save_result()
        with self.assertRaises(ValueError): self.build()

    def test_source_clip_binding_and_results_tampering_rejected(self):
        self.clip.write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError, 'clip hash'): self.build()
        self.row['clipSha256'] = tool.digest(self.clip); self.save_result()
        with self.assertRaisesRegex(ValueError, 'not the pinned'): self.build()
        self.result['bindingSha256'] = '0' * 64; self.save_result()
        with self.assertRaisesRegex(ValueError, 'bound failed'): self.build()

    def test_report_text_audio_and_fleet_binding_are_bound(self):
        self.row['text'] = 'Fremde Zeile wird hier bewusst als Beispiel erfunden.'; self.save_result()
        with self.assertRaisesRegex(ValueError, 'text or order'): self.build()
        self.row['text'] = self.text; self.save_result()
        self.result['inputs']['report.json'] = '0' * 64; self.save_result()
        with self.assertRaisesRegex(ValueError, 'bound failed'): self.build()
        self.result['inputs']['report.json'] = tool.digest(self.batch / 'report.json'); self.save_result()
        with patch.object(tool.binding_builder, 'build', return_value={**self.binding, 'lessonId': 'a/b/foreign'}), \
             patch.object(tool.review, 'validate', return_value=(self.episode, self.timeline)):
            with self.assertRaisesRegex(ValueError, 'does not reconstruct'):
                tool.build(self.batch, self.binding_path, self.segment, self.selection, self.root / 'fleet', 'task', self.pins, self.source_selection, ())

    def test_revision_requires_bound_independent_editorial_artifact(self):
        rev = self.root / 'revision.json'
        data = {'schema': 'new-lesson-retake-revision-v1', 'lessonId': 'a/b/c', 'turn': 0, 'bindingSha256': tool.digest(self.binding_path),
                'beforeText': self.text, 'afterText': 'Die Zahl drei wird erneut zu sich selbst addiert.', 'reason': 'Klarheit',
                'authorId': 'writer', 'reviewerId': 'reviewer', 'approved': True, 'independentReview': True,
                'checks': dict.fromkeys(tool.CHECKS, True)}
        rev.write_text(json.dumps(data)); rev.chmod(0o600)
        self.selection.write_text(json.dumps({'turns': [{'turn': 0, 'revisionArtifact': str(rev), 'revisionSha256': tool.digest(rev)}]}))
        self.assertEqual(self.build()[1][0]['replacementText'], data['afterText'])
        data['checks']['negation'] = False; rev.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'changed'): self.build()
        self.selection.write_text(json.dumps({'turns': [{'turn': 0, 'revisionArtifact': str(rev), 'revisionSha256': tool.digest(rev)}]}))
        with self.assertRaisesRegex(ValueError, 'editorial declaration'): self.build()


if __name__ == '__main__': unittest.main()
