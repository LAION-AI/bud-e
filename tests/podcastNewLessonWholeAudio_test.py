import importlib.util
import math
import sys
import unittest
from pathlib import Path

scripts = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(scripts))
spec = importlib.util.spec_from_file_location('whole_audit', scripts / 'audit-new-lesson-whole-audio.py')
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class WholeAudioTest(unittest.TestCase):
    def setUp(self):
        self.episode = {'turns': [{'type': 'speech'}, {'type': 'pause', 'duration_ms': 2000}, {'type': 'speech'}]}
        self.timeline = [{'turn': 0, 'start_s': .2, 'end_s': 1., 'text': 'nicht dreizehn'},
                         {'turn': 2, 'start_s': 3., 'end_s': 4., 'text': 'vier Katzen'}]
        self.quiet = [[0., .2], [1., 3.], [4., 4.2]]
        self.words = [{'word': 'nicht', 'start': .3, 'end': .5}, {'word': 'dreizehn', 'start': .6, 'end': .8},
                      {'word': 'vier', 'start': 3.2, 'end': 3.5}, {'word': 'Katzen', 'start': 3.6, 'end': 3.8}]

    def check(self, words=None, quiet=None, timeline=None, episode=None):
        return audit.evaluate(episode or self.episode, timeline or self.timeline, 4.2,
                              self.quiet if quiet is None else quiet, self.words, self.words if words is None else words)

    def test_valid(self):
        self.assertEqual(self.check()['wordCounts'], [[2, 2], [2, 2]])

    def test_runtime_numpy_times_and_invalid_values(self):
        import numpy as np
        words=[{**w,'start':np.float64(w['start']),'end':np.float64(w['end'])} for w in self.words]
        self.assertEqual(self.check(words=words)['wordCounts'], [[2,2],[2,2]])
        for value in (True,np.float64(float('nan')),np.float64(float('inf')),-1,'0.3'):
            bad=[dict(w) for w in words];bad[0]['start']=value
            with self.subTest(value=value), self.assertRaises(ValueError): self.check(words=bad)
        bad=[dict(w) for w in words];bad[1]['start']=np.float64(.1)
        with self.assertRaises(ValueError): self.check(words=bad)

    def test_gap_noise_and_unplanned_pause(self):
        with self.assertRaises(ValueError): self.check(quiet=[[0, .2], [1, 2], [2.1, 3], [4, 4.2]])
        with self.assertRaises(ValueError): self.check(episode={'turns': [{'type': 'speech'}, {'type': 'speech'}, {'type': 'speech'}]})

    def test_extra_word_tail_and_ambiguous_boundary(self):
        for w in ({'word': 'vier', 'start': 3.6, 'end': 3.8},
                  {'word': 'vier', 'start': 4.05, 'end': 4.1},
                  {'word': 'vier', 'start': .95, 'end': 1.05}):
            with self.assertRaises(ValueError): self.check(words=sorted(self.words + [w], key=lambda x: x['start']))

    def test_word_intervals_must_not_overlap_in_either_model(self):
        for delta in (1/16000, 1/48000, .05):
            bad=[dict(w) for w in self.words]; bad[1]['start']=bad[0]['end']-delta
            with self.subTest(delta=delta, model='second'), self.assertRaises(ValueError): self.check(words=bad)
            with self.subTest(delta=delta, model='first'), self.assertRaises(ValueError):
                audit.evaluate(self.episode,self.timeline,4.2,self.quiet,bad,self.words)
        touching=[dict(w) for w in self.words]; touching[1]['start']=touching[0]['end']
        self.assertEqual(self.check(words=touching)['wordCounts'], [[2,2],[2,2]])
        # A one-ulp representation difference at the identical PCM boundary
        # is not a real overlap; even one actual sample still fails above.
        bad=[dict(w) for w in self.words]; bad[1]['start']=math.nextafter(bad[0]['end'], -math.inf)
        self.assertEqual(self.check(words=bad)['wordCounts'], [[2,2],[2,2]])

    def test_estimated_emission_ends_do_not_imply_acoustic_overlap(self):
        words=[dict(w,endIsEstimated=True) for w in self.words]
        words[0]['end']=.7
        self.assertEqual(self.check(words=words)['wordCounts'], [[2,2],[2,2]])
        words[1]['start']=.2
        with self.assertRaises(ValueError): self.check(words=words)

    def test_number_and_negation(self):
        for replacement in ('nicht', 'fünf'):
            words = [dict(w) for w in self.words]
            words[1]['word'] = replacement
            with self.assertRaises(ValueError): self.check(words=words)
        words = self.words[1:]
        with self.assertRaises(ValueError): self.check(words=words)


if __name__ == '__main__': unittest.main()
