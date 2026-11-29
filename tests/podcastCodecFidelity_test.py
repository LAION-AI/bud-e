from pathlib import Path
import sys
import unittest
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from podcast_codec_fidelity import compare


class FidelityTest(unittest.TestCase):
    def setUp(self):
        t = np.arange(32000) / 16000
        self.audio = .25 * np.sin(2*np.pi*600*t)

    def test_normal_encoder_gain_is_allowed_but_recorded(self):
        proof = compare(self.audio, .97*self.audio)
        self.assertTrue(proof['passed']); self.assertAlmostEqual(proof['gain'], .97)

    def test_local_word_deletion_insertion_and_replacement_are_rejected(self):
        for change in ('delete', 'replace', 'shift'):
            b = self.audio.copy()
            if change == 'delete': b[16000:17600] = 0
            elif change == 'replace': b[16000:17600] *= -1
            else: b = np.roll(b, 100)
            with self.subTest(change=change), self.assertRaises(ValueError): compare(self.audio, b)

    def test_new_sound_in_quiet_tail_is_rejected(self):
        a = self.audio.copy(); a[-8000:] = 0
        b = .97*a; b[-4000:] = self.audio[-4000:]*.5
        with self.assertRaises(ValueError): compare(a, b)

    def test_truncated_invalid_or_silent_reference_is_rejected(self):
        for a,b in ((self.audio,self.audio[:-1]), (np.zeros(32000),np.zeros(32000)),
                    (self.audio,self.audio*np.nan)):
            with self.assertRaises(ValueError): compare(a,b)


if __name__ == '__main__': unittest.main()
