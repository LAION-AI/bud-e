import importlib.util
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent
def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    obj = importlib.util.module_from_spec(spec); spec.loader.exec_module(obj); return obj

fixture = load('mixed_mp3_fixture', HERE / 'podcastLessonSpliceRender_test.py')
mp3 = load('mixed_mp3_verifier', HERE.parent / 'scripts/verify-new-lesson-mixed-mp3.py')


class MixedMp3Test(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SpliceRenderTest('test_mixed_real_audio_and_declared_pause'); self.f.setUp()
        self.proof = self.f.run_render('out'); self.audio = self.f.root / 'out/assembled.wav'
        self.f.root.chmod(0o700)
        self.context = {'proofSha256': 'a'*64, 'choicesSha256': 'b'*64, 'modelBaselineSha256': 'c'*64}
    def tearDown(self): self.f.tearDown()
    def run_test(self, output, words=None, check=None):
        return mp3.run(self.f.episode, self.f.checked, self.audio, self.proof, self.f.root / output,
                       lambda _: (self.f.words, self.f.words if words is None else words),
                       check or (lambda: self.f.checked), self.context)
    def test_encoded_audio_checked(self):
        proof = self.run_test('mp3')
        self.assertFalse(proof['adoptionAllowed']); self.assertFalse(proof['humanListeningReview'])
        self.assertEqual(mp3.pcm.digest(self.f.root / 'mp3/audio.mp3'), proof['mp3Sha256'])
    def test_negation_and_tail_rejected(self):
        for i, words in enumerate((self.f.words[1:], self.f.words + [{'word':'Extra', 'start':3.8, 'end':3.9}])):
            with self.subTest(i=i), self.assertRaises(ValueError): self.run_test('bad'+str(i), words)
            self.assertFalse((self.f.root / ('bad'+str(i))).exists())
    def test_encoded_overlapping_word_intervals_are_rejected(self):
        for i, delta in enumerate((1/16000, 1/48000, .05)):
            words=[dict(w) for w in self.f.words]
            words[1]['start']=words[0]['end']-delta
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                self.run_test('overlap'+str(i), words)
            self.assertFalse((self.f.root / ('overlap'+str(i))).exists())
    def test_encoded_touching_word_intervals_are_allowed(self):
        words=[dict(w) for w in self.f.words]; words[1]['start']=words[0]['end']
        self.assertTrue(self.run_test('touching',words)['diagnosticPassed'])
    def test_changed_provenance_or_pcm_rejected(self):
        with self.assertRaises(ValueError): self.run_test('changed', check=lambda: {'clips': []})
        with self.audio.open('r+b') as f: f.seek(10000); f.write(b'xx')
        with self.assertRaises(ValueError): self.run_test('changedpcm')

    def test_codec_artifact_requires_correct_reference_and_protected_cross_check(self):
        # A single decoder typo in a full script, not a short-answer mismatch.
        tokens=['Nicht']+['Beispiel']*38+['drei.']
        text=' '.join(tokens)
        self.f.episode['turns'][0]['text']=text; self.f.checked['clips'][0]['text']=text
        self.f.words=[{'word':token,'start':.2+i*.015,'end':.212+i*.015} for i,token in enumerate(tokens)]+self.f.words[-2:]
        self.proof=self.f.run_render('long-source'); self.audio=self.f.root/'long-source/assembled.wav'
        bad=[dict(w) for w in self.f.words]; bad[0]['word']='mich'
        def recognize(path):
            return (bad, self.f.words) if Path(path).suffix=='.mp3' else (self.f.words,self.f.words)
        proof=mp3.run(self.f.episode,self.f.checked,self.audio,self.proof,self.f.root/'codec-advisory',
                      recognize,lambda:self.f.checked,self.context)
        self.assertEqual(proof['freshAnalysis']['analysis']['verificationMode'],'verified-source-pcm-and-codec-fidelity')
        self.assertTrue(proof['freshAnalysis']['codecFidelity']['passed'])
        def both_wrong(path):
            return (bad,bad) if Path(path).suffix=='.mp3' else (self.f.words,self.f.words)
        with self.assertRaises(ValueError):
            mp3.run(self.f.episode,self.f.checked,self.audio,self.proof,self.f.root/'both-wrong',
                    both_wrong,lambda:self.f.checked,self.context)


if __name__ == '__main__': unittest.main()
