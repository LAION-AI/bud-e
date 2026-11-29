import importlib.util
import json
import math
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
spec = importlib.util.spec_from_file_location('new_lesson_gate', Path(__file__).resolve().parents[1] / 'scripts/stage-new-lesson-gate.py')
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class NewLessonGateTest(unittest.TestCase):
    def test_real_fleet_materialization_and_segment_schema(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); batch = root / 'batch'; batch.mkdir()
            repos = [root / 'one', root / 'two']
            source = 'learning-paths/a/b/01.json'; script_path = 'podcast-scripts/a/01.json'
            lesson = {'key': 'c', 'title': {'de': 'Titel'}}
            script = {'title': 'Titel', 'pathFile': '01.json', 'coverage': {}, 'turns': ['Nicht drei.'], 'thinkingAfter': []}
            for repo in repos:
                for name, data in ((source, lesson), (script_path, script)):
                    path = repo / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(json.dumps(data))
            speech = {'type': 'speech', 'speaker': 'host', 'text': 'Nicht drei.',
                      'direction': 'warm, gently curious; relaxed, spontaneous, gently spoken', 'pause_after_ms': 400}
            episode = {'language': 'de', 'title': 'Titel', 'options': {'best_of': 8}, 'turns': [speech]}
            mapping = [{'key': 'c', 'title': 'Titel', 'pathFile': '01.json', 'sourceFile': source,
                        'script': script_path, 'coverage': {}, 'firstTurn': 0, 'endTurn': 1,
                        'sourceSha256': gate.digest(repos[0] / source), 'scriptSha256': gate.digest(repos[0] / script_path)}]
            report = {'job': {'state': 'completed'}, 'script': episode,
                      'timeline': [{'turn': 0, 'text': 'Nicht drei.', 'start_s': 0, 'end_s': 1}]}
            for name, value in (('episode.json', episode), ('mapping.json', mapping), ('report.json', report)):
                (batch / name).write_text(json.dumps(value))
            (batch / 'original.mp3').write_bytes(b'synthetic-audio')
            task = root / 'fleet-task'; task.mkdir()
            materialized = task / 'materialized.json'
            materialized.write_text(json.dumps({'audioSha256': gate.digest(batch / 'original.mp3'),
                                                 'reportSha256': gate.digest(batch / 'report.json')}))
            preparation = root / 'preparation.json'
            preparation.write_text(json.dumps({'batches': [{'batchFolder': str(batch), 'episodeSha256': gate.digest(batch / 'episode.json')}]}))
            binding = {'episodeSha256': gate.digest(batch / 'episode.json'), 'mappingSha256': gate.digest(batch / 'mapping.json'),
                       'materializedPath': str(materialized), 'materializedSha256': gate.digest(materialized),
                       'preparationSha256': gate.digest(preparation)}
            inputs = {name: gate.digest(path) for name, path in gate.review.input_paths(batch, binding).items()}
            clip = root / 'turn-0000.wav'; clip.write_bytes(b'synthetic-clip')
            words = [{'word': 'Nicht', 'start': 0.1, 'end': 0.3}, {'word': 'drei.', 'start': 0.4, 'end': 0.6}]
            result = {'schema': 'new-lesson-segment-review-v1', 'passed': False, 'segmentAsrPassed': True,
                      'inputs': inputs, 'binding': binding, 'turns': [{'turn': 0, 'text': 'Nicht drei.',
                      'clipSha256': gate.digest(clip), 'passed': True, 'whisperWords': words, 'parakeetWords': words}]}
            review_path = root / 'results.json'; review_path.write_text(json.dumps(result))
            self.assertEqual(gate.check_turn_evidence(batch, binding, review_path, repos)['turns'], 1)
            result['segmentAsrPassed'] = False; review_path.write_text(json.dumps(result))
            with self.assertRaises(ValueError): gate.check_turn_evidence(batch, binding, review_path, repos)
            result['segmentAsrPassed'] = True; result['passed'] = True; review_path.write_text(json.dumps(result))
            with self.assertRaises(ValueError): gate.check_turn_evidence(batch, binding, review_path, repos)
            result['passed'] = False; review_path.write_text(json.dumps(result))
            materialized.write_text('{}')
            with self.assertRaises(ValueError): gate.check_turn_evidence(batch, binding, review_path, repos)

    def test_whole_audio_pcm_and_binding_rechecked(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory); audio = base / 'original.mp3'
            with wave.open(str(audio), 'wb') as out:
                out.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
                out.writeframes(b''.join(struct.pack('<h', int(9000 * math.sin(i * .1)) if 3200 <= i < 16000 or 48000 <= i < 64000 else 0) for i in range(67200)))
            episode = {'turns': [{'type': 'speech'}, {'type': 'pause', 'duration_ms': 2000}, {'type': 'speech'}]}
            timeline = [{'turn': 0, 'start_s': .2, 'end_s': 1., 'text': 'nicht dreizehn'},
                        {'turn': 2, 'start_s': 3., 'end_s': 4., 'text': 'vier Katzen'}]
            words = [{'word': 'nicht', 'start': .3, 'end': .5}, {'word': 'dreizehn', 'start': .6, 'end': .8},
                     {'word': 'vier', 'start': 3.2, 'end': 3.5}, {'word': 'Katzen', 'start': 3.6, 'end': 3.8}]
            clips = []
            for item in timeline:
                clip = base / ('turn-%04d.wav' % item['turn'])
                gate.audit.fleet.command(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1', '-ss', str(item['start_s']),
                    '-t', str(item['end_s'] - item['start_s']), '-i', str(audio), '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', str(clip)])
                clips.append(gate.digest(clip))
            mapping = {'subject': 'a', 'module': 'b', 'key': 'c', 'sourceSha256': 'a' * 64, 'scriptSha256': 'b' * 64}
            (base / 'mapping.json').write_text(json.dumps([mapping]))
            binding, turn, selection, editorial = [base / n for n in ('binding.json', 'turn.json', 'selection.json', 'editorial.json')]
            for file in (binding, turn, selection, editorial): file.write_text('{}')
            editorial.chmod(0o600)
            selection.write_text(json.dumps({'paths': [{'id': 'a/b/c', 'reviewArtifact': str(editorial),
                'reviewArtifactSha256': gate.digest(editorial), 'reviewerId': 'editor'}]}))
            inputs = {'original.mp3': gate.digest(audio)}
            samples = gate.audit.fleet.samples(audio); duration = len(samples) / 16000
            quiet = gate.audit.fleet.cleanup.quiet_intervals(samples, minimum=.01)
            proof = {'schema': 'new-lesson-whole-audio-v1', 'diagnosticPassed': True, 'releaseApproved': False,
                     'inputs': inputs, 'segmentReviewSha256': gate.digest(turn), 'bindingSha256': gate.digest(binding),
                     'clipSha256': clips, 'sourceSha256': mapping['sourceSha256'], 'scriptSha256': mapping['scriptSha256'],
                     'quietThresholdDb': -42, 'whisperRevision': '536b0662742c02347bc0e980a01041f333bce120',
                     'parakeetRevision': gate.audit.fleet.asr.MODEL_REVISION, 'duration': duration,
                     'quietIntervals': quiet, 'whisperWords': words, 'parakeetWords': words,
                     'analysis': gate.audit.evaluate(episode, timeline, duration, quiet, words, words)}
            whole = base / 'whole.json'; whole.write_text(json.dumps(proof))
            editor = {'id': 'a/b/c', 'sourceSha256': 'a' * 64, 'scriptSha256': 'b' * 64, 'reviewerId': 'editor'}
            with patch.object(gate.audit, 'check_segment', return_value=(episode, timeline, inputs, clips)), \
                    patch.object(gate.editorial, 'verify_files', return_value=editor):
                def verify(): return gate.verify_whole_audit(base, binding, turn, whole, selection, editorial, ())
                self.assertFalse(verify()['releaseApproved'])
                for field, bad in [('bindingSha256', 'bad'), ('clipSha256', ['bad']), ('quietIntervals', []),
                                   ('duration', 99), ('whisperWords', words[:-1])]:
                    saved = proof[field]; proof[field] = bad; whole.write_text(json.dumps(proof))
                    with self.subTest(field=field), self.assertRaises(ValueError): verify()
                    proof[field] = saved
                proof['parakeetWords'] = [*words, {'word': 'extra', 'start': 4.1, 'end': 4.15}]
                whole.write_text(json.dumps(proof))
                with self.assertRaises(ValueError): verify()

    def test_missing_or_tampered_turn_evidence_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            batch = Path(directory)
            for name in ('episode.json', 'mapping.json', 'materialized.json', 'report.json', 'original.mp3'):
                (batch / name).write_text(name)
            binding = {'episodeSha256': gate.digest(batch / 'episode.json')}
            result = {'schema': 'new-lesson-segment-review-v1', 'segmentAsrPassed': True,
                      'inputs': {n: gate.digest(batch / n) for n in ('episode.json', 'mapping.json', 'materialized.json', 'report.json', 'original.mp3')},
                      'binding': binding, 'passed': False, 'turns': []}
            path = batch / 'results.json'
            path.write_text(json.dumps(result))
            timeline = [{'turn': 0, 'text': 'Beispiel'}]
            with patch.object(gate.audit.review, 'validate', return_value=({}, timeline)):
                with self.assertRaisesRegex(ValueError, 'Missing segment'):
                    gate.check_turn_evidence(batch, binding, path, ())
                result['turns'] = [{'turn': 0, 'text': 'Beispiel', 'passed': True, 'clipSha256': 'bad'}]
                path.write_text(json.dumps(result))
                with self.assertRaises((ValueError, FileNotFoundError)):
                    gate.check_turn_evidence(batch, binding, path, ())

    def test_missing_full_audio_fails_closed(self):
        with self.assertRaisesRegex(ValueError, 'not integrated'):
            gate.check_complete_audio_and_pauses({}, None)

    def test_claimed_full_audio_success_still_fails(self):
        with self.assertRaisesRegex(ValueError, 'not integrated'):
            gate.check_complete_audio_and_pauses({'audioSha256': 'a' * 64},
                {'passed': True, 'dualASR': True, 'tail': True, 'pauses': True, 'audioSha256': 'a' * 64})

    def test_mismatched_audio_claim_still_fails(self):
        with self.assertRaisesRegex(ValueError, 'not integrated'):
            gate.check_complete_audio_and_pauses({'audioSha256': 'a' * 64},
                {'passed': True, 'audioSha256': 'b' * 64})


if __name__ == '__main__': unittest.main()
