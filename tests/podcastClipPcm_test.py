from pathlib import Path
import sys
import unittest
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import podcast_clip_pcm as tool
import podcast_audio_cleanup as cleanup


class ClipFinishingTests(unittest.TestCase):
    def raw(self, samples):
        return np.repeat(np.rint(samples * 32768).astype('<i2'), 3).tobytes()

    def test_verified_ordinary_clip_bytes_stay_identical(self):
        samples = np.zeros(16000, dtype='float32')
        samples[3200:12800] = .2 * np.sin(np.arange(9600) * .1)
        raw = self.raw(samples)
        result, edits = tool.finish(samples, raw, cleanup)
        self.assertEqual(result, raw); self.assertIsNone(edits)

    def test_long_quiet_is_shortened_without_deleting_any_voiced_sample(self):
        samples = np.zeros(64000, dtype='float32')
        samples[3200:8000] = .2 * np.sin(np.arange(4800) * .1)
        samples[40000:44800] = .2 * np.sin(np.arange(4800) * .13)
        raw = self.raw(samples); result, edits = tool.finish(samples, raw, cleanup)
        original = np.frombuffer(raw, dtype='<i2'); changed = np.frombuffer(result, dtype='<i2')
        np.testing.assert_array_equal(original[original != 0], changed[changed != 0])
        self.assertLess(len(result), len(raw)); self.assertTrue(edits['quietEdits'])
        quiet = cleanup.quiet_intervals(changed.astype('float32') / 32768, rate=48000, minimum=.01)
        self.assertTrue(all(b - a <= 1 for a, b in quiet))
        self.assertTrue(any(op['fadeOutFrames'] == 4800 for op in edits['operations'] if op['kind'] == 'keep-quiet-cut-range'))

    def test_low_level_boundary_is_padded_never_cut(self):
        samples = np.zeros(16000, dtype='float32'); samples[:100] = .012
        samples[4000:12800] = .2 * np.sin(np.arange(8800) * .1)
        raw = self.raw(samples); result, edits = tool.finish(samples, raw, cleanup)
        self.assertEqual(result, bytes(5760 * 2) + raw)
        self.assertEqual(edits['operations'], [{'kind': 'pad-quiet-boundary', 'side': 'in', 'frames': 5760}])

    def test_short_edges_do_not_inflate_joins_or_thinking_pause(self):
        samples = np.zeros(32000, dtype='float32')
        samples[8000:24000] = .2 * np.sin(np.arange(16000) * .1)
        result, edits = tool.finish(samples, self.raw(samples), cleanup)
        quiet = cleanup.quiet_intervals(np.frombuffer(result, dtype='<i2').astype('float32') / 32768,
                                        rate=48000, minimum=.01)
        duration = len(result) / 2 / 48000
        self.assertLessEqual(quiet[0][1] + duration - quiet[-1][0], .41)
        self.assertTrue(edits)

    def test_short_natural_quiet_edge_is_padded_without_touching_speech(self):
        samples=np.zeros(16000,dtype='float32')
        samples[3200:15680]=.2*np.sin(np.arange(12480)*.1)
        raw=self.raw(samples);result,edits=tool.finish(samples,raw,cleanup)
        self.assertEqual(result,raw+bytes(5760*2))
        self.assertEqual(edits['operations'],[{'kind':'pad-quiet-boundary','side':'out','frames':5760}])

    def test_silence_loud_boundary_and_bad_duration_remain_rejected(self):
        for samples in [np.zeros(32000, dtype='float32'), .2 * np.sin(np.arange(16000) * .1)]:
            with self.assertRaises(ValueError): tool.finish(samples, self.raw(samples), cleanup)
        samples = np.zeros(16000, dtype='float32')
        with self.assertRaises(ValueError): tool.finish(samples, b'\0\0' * 10, cleanup)


if __name__ == '__main__': unittest.main()
