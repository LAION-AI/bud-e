import copy
import importlib.util
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent
def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    obj = importlib.util.module_from_spec(spec); spec.loader.exec_module(obj); return obj

fixture = load('mixed_pcm_fixture', HERE / 'podcastLessonSpliceRender_test.py')
verifier = load('mixed_pcm_verifier', HERE.parent / 'scripts/verify-new-lesson-mixed-pcm.py')


class MixedPcmTest(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SpliceRenderTest('test_mixed_real_audio_and_declared_pause')
        self.f.setUp()
        self.proof = self.f.run_render('out')
        self.audio = self.f.root / 'out/assembled.wav'

    def tearDown(self): self.f.tearDown()

    def check(self, proof=None):
        return verifier.verify_pcm(self.f.episode, self.f.checked, self.audio, proof or self.proof)

    def test_real_pcm_and_timeline(self):
        self.assertEqual(self.check()['frames'], 4 * verifier.RATE)

    def test_mutated_timeline_binding_and_pause(self):
        for field in ('timeline', 'declaredPauses', 'sourceBindingSha256'):
            bad = copy.deepcopy(self.proof); bad[field] = []
            with self.subTest(field=field), self.assertRaises(ValueError): self.check(bad)

    def test_tampered_pcm_even_with_rehashed_proof(self):
        with self.audio.open('r+b') as f:
            f.seek(10000); f.write(b'\x01\x02')
        bad = copy.deepcopy(self.proof); bad['audioSha256'] = verifier.digest(self.audio)
        with self.assertRaisesRegex(ValueError, 'PCM differs'): self.check(bad)

    def test_changed_source_clip_and_tail(self):
        with self.f.clips[0].open('ab') as f: f.write(b'changed')
        with self.assertRaises(ValueError): self.check()
        self.f.clips[0].write_bytes(self.f.clips[0].read_bytes()[:-7])
        with self.audio.open('ab') as f: f.write(b'tail')
        with self.assertRaises(ValueError): self.check()


if __name__ == '__main__': unittest.main()
