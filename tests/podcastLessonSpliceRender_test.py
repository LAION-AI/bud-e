import importlib.util
import math
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import wave

scripts = Path(__file__).resolve().parents[1] / 'scripts'; sys.path.insert(0, str(scripts))
spec = importlib.util.spec_from_file_location('splice_renderer', scripts / 'render-new-lesson-splice.py')
renderer = importlib.util.module_from_spec(spec); spec.loader.exec_module(renderer)


class SpliceRenderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.clips = []
        for i in range(2):
            path = self.root / f'clip-{i}.wav'
            with wave.open(str(path), 'wb') as w:
                w.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
                w.writeframes(b''.join(struct.pack('<h', int((7000+i*1000)*math.sin(n*.1)) if 3200 <= n < 12800 else 0) for n in range(16000)))
            self.clips.append(path)
        self.episode = {'turns': [{'type': 'speech', 'speaker': 'host', 'text': 'Nicht drei.'},
                                  {'type': 'pause', 'duration_ms': 2000},
                                  {'type': 'speech', 'speaker': 'guest', 'text': 'Vier Katzen.'}]}
        self.checked = {'sourceBindingSha256': 'a'*64, 'sourceSegmentReviewSha256': 'b'*64, 'clips': [
            {'turn': 0, 'origin': 'original', 'speaker': 'host', 'text': 'Nicht drei.', 'clipPath': str(self.clips[0]), 'clipSha256': renderer.digest(self.clips[0])},
            {'turn': 2, 'origin': 'retake', 'speaker': 'guest', 'text': 'Vier Katzen.', 'chunks': [
                {'speaker': 'guest', 'text': 'Vier Katzen.', 'clipPath': str(self.clips[1]), 'clipSha256': renderer.digest(self.clips[1])}]}]}
        self.words = [{'word': 'Nicht', 'start': .25, 'end': .4}, {'word': 'drei.', 'start': .5, 'end': .7},
                      {'word': 'Vier', 'start': 3.25, 'end': 3.4}, {'word': 'Katzen.', 'start': 3.5, 'end': 3.7}]
        self.context = {'choicesSha256': 'c'*64, 'modelBaselineSha256': 'd'*64}

    def tearDown(self): self.tmp.cleanup()
    def run_render(self, name, words=None, recheck=None):
        return renderer.assemble(self.episode, self.checked, self.root / name,
                                 lambda _: (self.words, self.words if words is None else words),
                                 recheck or (lambda: self.checked), self.context)

    def test_mixed_real_audio_and_declared_pause(self):
        result = self.run_render('out')
        self.assertEqual(result['totalFrames'], 4 * renderer.RATE)
        self.assertFalse(result['releaseApproved']); self.assertFalse(result['adoptionAllowed'])
        self.assertEqual(result['declaredPauses'], [{'start': 1., 'end': 3.}])
        self.assertEqual(renderer.digest(self.root / 'out/assembled.wav'), result['audioSha256'])
        self.assertTrue((self.root / 'out/proof.json').is_file())

    def test_runtime_numpy_timestamps_are_checked(self):
        import numpy as np
        self.words=[{**w,'start':np.float64(w['start']),'end':np.float64(w['end'])} for w in self.words]
        self.run_render('numpy')
        bad=[dict(w) for w in self.words];bad[0]['start']=True
        with self.assertRaises(ValueError): self.run_render('bool',words=bad)
        bad=[dict(w) for w in self.words];bad[0]['start']=np.float64(float('nan'))
        with self.assertRaises(ValueError): self.run_render('nan',words=bad)

    def test_negation_tail_and_source_changes_fail_without_proof(self):
        for i, words in enumerate((self.words[1:], self.words + [{'word': 'Zusatz.', 'start': 3.8, 'end': 3.9}])):
            with self.subTest(i=i), self.assertRaises(ValueError): self.run_render('bad-' + str(i), words)
            self.assertFalse((self.root / ('bad-' + str(i)) / 'proof.json').exists())
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.run_render('stale', recheck=lambda: {'clips': []})
        self.assertFalse((self.root / 'stale/proof.json').exists())

    def test_duplicate_clip_and_speaker_are_rejected(self):
        self.checked['clips'][1]['chunks'][0]['clipPath'] = str(self.clips[0])
        self.checked['clips'][1]['chunks'][0]['clipSha256'] = renderer.digest(self.clips[0])
        with self.assertRaisesRegex(ValueError, 'Reusing'): self.run_render('duplicate')
        self.checked['clips'][1]['chunks'][0]['speaker'] = 'host'
        with self.assertRaisesRegex(ValueError, 'speaker'): self.run_render('speaker')

    def test_loud_boundary_and_undeclared_long_silence_rejected(self):
        path = self.clips[0]
        with wave.open(str(path), 'wb') as w:
            w.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
            w.writeframes(b''.join(struct.pack('<h', int(9000*math.sin(n*.1))) for n in range(16000)))
        self.checked['clips'][0]['clipSha256'] = renderer.digest(path)
        with self.assertRaisesRegex(ValueError, 'boundaries'): self.run_render('boundary')

    def test_long_silent_clip_and_changed_rendered_bytes_fail(self):
        path = self.clips[0]
        with wave.open(str(path), 'wb') as w:
            w.setparams((1, 2, 16000, 0, 'NONE', 'not compressed')); w.writeframes(b'\0\0' * 19200)
        self.checked['clips'][0]['clipSha256'] = renderer.digest(path)
        with self.assertRaisesRegex(ValueError, 'long silence'): self.run_render('quiet')
        with wave.open(str(path), 'wb') as w:
            w.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
            w.writeframes(b''.join(struct.pack('<h', int(7000*math.sin(n*.1)) if 3200 <= n < 12800 else 0) for n in range(16000)))
        self.checked['clips'][0]['clipSha256'] = renderer.digest(path)
        def mutate(audio):
            with audio.open('ab') as f: f.write(b'tamper')
            return self.words, self.words
        with self.assertRaisesRegex(ValueError, 'changed'):
            renderer.assemble(self.episode, self.checked, self.root / 'changed', mutate, lambda: self.checked, self.context)
        self.assertFalse((self.root / 'changed/proof.json').exists())


if __name__ == '__main__': unittest.main()
