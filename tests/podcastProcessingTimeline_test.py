import copy
import importlib.util
from pathlib import Path
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
spec = importlib.util.spec_from_file_location('processing_timeline_test', SCRIPTS / 'lesson_audio_timeline.py')
timeline = importlib.util.module_from_spec(spec); spec.loader.exec_module(timeline)


class ProcessingTimelineTest(unittest.TestCase):
    def setUp(self):
        self.episode = {'options': {'best_of': 8}, 'turns': [
            {'type': 'speech', 'speaker': 'host', 'text': 'Nicht drei.', 'pause_after_ms': 400},
            {'type': 'pause', 'duration_ms': 2000},
            {'type': 'speech', 'speaker': 'guest', 'text': 'Vier Katzen.', 'pause_after_ms': 400}]}
        self.raw = [{'turn': 0, 'speaker': 'host', 'text': 'Nicht drei.', 'start_s': 0., 'end_s': 1.},
                    {'turn': 2, 'speaker': 'guest', 'text': 'Vier Katzen.', 'start_s': 3., 'end_s': 4.}]
        self.report = {'script': {'options': {'voice_conversion': True}}, 'timeline': self.raw,
            'provenance': {'voice_conversion': True, 'references': {'host': {'sha256': 'a' * 64}, 'guest': {'sha256': 'b' * 64}}},
            'voice_conversion': {'converter': timeline.CONVERTER, 'revision': timeline.CONVERTER_REVISION, 'experimental': False,
                'turns': [{'turn': 0, 'speaker': 'host', 'reference': 'reference_s1', 'seconds': 1., 'target_sha256': 'a' * 64},
                          {'turn': 2, 'speaker': 'guest', 'reference': 'reference_s2', 'seconds': 1., 'target_sha256': 'b' * 64}]},
            'sidon_enhancement': {'input_seconds': 4.4, 'output_seconds': 4.4}}

    def test_reconstruction_preserves_report_and_all_scripted_gaps(self):
        before = copy.deepcopy(self.report)
        result, proof = timeline.resolve(self.episode, self.report, 70400)
        self.assertEqual([(r['start_s'], r['end_s']) for r in result], [(0., 1.), (3.4, 4.4)])
        self.assertEqual(proof['totalFrames'], 211200); self.assertFalse(proof['contentVerified'])
        self.assertFalse(proof['reportModified']); self.assertEqual(self.report, before)

    def test_actual_pcm_not_a_fitted_scaling_is_required(self):
        for samples in (70000, 72000, 160000):
            with self.subTest(samples=samples), self.assertRaises(ValueError): timeline.resolve(self.episode, self.report, samples)

    def test_old_proofs_keep_their_original_report_intervals(self):
        self.assertEqual(timeline.from_result(self.episode, self.report, {}, bytes(70400)), self.raw)
        resolved, proof = timeline.resolve(self.episode, self.report, 70400)
        self.assertEqual(timeline.from_result(self.episode, self.report, {'timelineResolution': proof}, bytes(70400)), resolved)
        proof['totalFrames'] += 1
        with self.assertRaises(ValueError): timeline.from_result(self.episode, self.report, {'timelineResolution': proof}, bytes(70400))

    def test_unknown_converter_missing_turn_reference_or_duration_mismatch_rejected(self):
        changes = [lambda r: r['voice_conversion'].update(revision='unknown'),
                   lambda r: r['voice_conversion']['turns'].pop(),
                   lambda r: r['voice_conversion']['turns'][0].update(reference='reference_s2'),
                   lambda r: r['voice_conversion']['turns'][0].update(target_sha256='c' * 64),
                   lambda r: r['voice_conversion']['turns'][0].update(seconds=.9),
                   lambda r: r['sidon_enhancement'].update(output_seconds=4.5)]
        for change in changes:
            report = copy.deepcopy(self.report); change(report)
            with self.subTest(change=change), self.assertRaises(ValueError): timeline.resolve(self.episode, report, 70400)

    def test_no_conversion_retains_legacy_timing(self):
        self.report.pop('voice_conversion')
        self.assertEqual(timeline.resolve(self.episode, self.report, 64000), (self.raw, None))


if __name__ == '__main__': unittest.main()
