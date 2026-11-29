import importlib.util
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np


SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
spec = importlib.util.spec_from_file_location('parakeet_windows', SCRIPTS / 'podcast-parakeet-asr.py')
asr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(asr)


class TestWindows(unittest.TestCase):
    def assert_cover(self, waveform, ranges):
        self.assertEqual(ranges[0]['startSample'], 0)
        self.assertEqual(ranges[-1]['endSample'], len(waveform))
        for i, row in enumerate(ranges):
            self.assertGreater(row['endSample'], row['startSample'])
            self.assertLessEqual(row['endSample'] - row['startSample'], asr.MAX_WINDOW_SAMPLES)
            if i:
                self.assertEqual(ranges[i - 1]['endSample'], row['startSample'])
        np.testing.assert_array_equal(np.concatenate([
            waveform[r['startSample']:r['endSample']] for r in ranges]), waveform)

    def test_hard_limits_preserve_sub_100ms_remainder(self):
        for size in (1, 1599, 1600, 448000, 448001, 449599, 897123):
            with self.subTest(size=size):
                waveform = np.full(size, .25, dtype='<f4')
                ranges = asr.window_ranges(waveform)
                self.assert_cover(waveform, ranges)
                self.assertEqual(ranges[-1]['cutKind'], 'recording-end')
                for row in ranges[:-1]:
                    self.assertEqual(row['cutKind'], 'hard-limit-no-quiet')
                    self.assertEqual(row['cutBeforeLimitSamples'], 0)

    def test_latest_measured_quiet_midpoint(self):
        waveform = np.full(60 * asr.SAMPLE_RATE, .25, dtype='<f4')
        waveform[25 * asr.SAMPLE_RATE:26 * asr.SAMPLE_RATE] = 0
        waveform[27 * asr.SAMPLE_RATE:28 * asr.SAMPLE_RATE] = .001
        ranges = asr.window_ranges(waveform)
        self.assert_cover(waveform, ranges)
        self.assertEqual(ranges[0]['endSample'], int(27.5 * asr.SAMPLE_RATE))
        self.assertEqual(ranges[0]['cutKind'], 'quiet-midpoint')
        self.assertEqual(ranges[0]['cutBeforeLimitSamples'], asr.SAMPLE_RATE // 2)
        self.assertEqual(ranges[0]['quietIntervalSamples'], [432000, 448000])

    def test_short_quiet_or_quiet_outside_search_is_not_cut(self):
        waveform = np.full(29 * asr.SAMPLE_RATE, .25, dtype='<f4')
        waveform[:asr.SAMPLE_RATE] = 0
        waveform[27 * asr.SAMPLE_RATE:27 * asr.SAMPLE_RATE + 1440] = 0
        self.assertEqual(asr.window_ranges(waveform)[0]['cutKind'], 'hard-limit-no-quiet')

    def test_empty_audio(self):
        self.assertEqual(asr.window_ranges(np.array([], dtype='<f4')), [])

    def test_cache_requires_new_algorithm(self):
        prior = {'sha256': 'audio', 'modelRevision': asr.MODEL_REVISION}
        self.assertFalse(asr.cache_matches(prior, 'audio'))
        prior['windowingAlgorithm'] = 'old-overlap'
        self.assertFalse(asr.cache_matches(prior, 'audio'))
        prior['windowingAlgorithm'] = asr.WINDOWING_ALGORITHM
        self.assertTrue(asr.cache_matches(prior, 'audio'))
        self.assertFalse(asr.cache_matches(prior, 'changed'))

    def test_recognition_offsets_coverage_and_repetitions_are_raw(self):
        @dataclass
        class Result:
            text: str
            tokens: list
            timestamps: list

        class FakeModel:
            def __init__(self):
                self.parts = []

            def recognize(self, part, sample_rate):
                self.parts.append(part.copy())
                self.sample_rate = sample_rate
                return Result('noch einmal noch einmal', ['▁noch', '▁einmal', '▁noch', '▁einmal'],
                              [0., .01, .02, .03])

        waveform = np.full(asr.MAX_WINDOW_SAMPLES + 800, .25, dtype='<f4')
        model = FakeModel()
        with patch('subprocess.run', return_value=SimpleNamespace(stdout=waveform.tobytes())):
            duration, windows = asr.recognize(model, Path('unused.wav'))
        np.testing.assert_array_equal(np.concatenate(model.parts), waveform)
        self.assertEqual(duration, len(waveform) / asr.SAMPLE_RATE)
        self.assertEqual(model.sample_rate, asr.SAMPLE_RATE)
        self.assertEqual([w['offsetSeconds'] for w in windows], [0., 28.])
        self.assertEqual([len(p) for p in model.parts], [448000, 800])
        self.assertEqual(windows[0]['text'], 'noch einmal noch einmal')
        self.assertEqual(windows[0]['tokens'], ['▁noch', '▁einmal', '▁noch', '▁einmal'])
        self.assertEqual(windows[0]['timestamps'], [0., .01, .02, .03])
        self.assertEqual(windows[0]['windowing']['cutKind'], 'hard-limit-no-quiet')
        self.assertEqual(windows[1]['windowing']['endSample'], len(waveform))
        self.assertTrue(all(w['windowingAlgorithm'] == asr.WINDOWING_ALGORITHM for w in windows))


if __name__ == '__main__':
    unittest.main()
