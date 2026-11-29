import importlib.util
import fcntl
import json
from pathlib import Path
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    obj = importlib.util.module_from_spec(spec); spec.loader.exec_module(obj); return obj

fixture = load('mixed_verify_fixture', HERE/'podcastLessonSpliceRender_test.py')
verifier = load('mixed_candidate_verify_test', HERE.parent/'scripts/verify-new-lesson-mixed-candidate.py')


class VerifyTest(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SpliceRenderTest('test_mixed_real_audio_and_declared_pause'); self.f.setUp()
        self.f.root.chmod(0o700); self.proof = self.f.run_render('rendered'); self.audio = self.f.root/'rendered/assembled.wav'
        self.repos = [self.f.root/'a', self.f.root/'b']; self.batch = self.f.root/'batch'; self.batch.mkdir()
        self.source = 'learning-paths/physik/01-example.json'
        lesson = {'screens':[{'blocks':[{'kind':'sources','items':[{'label':{'de':'Institut'},'url':'https://example.org/ref'}]}]}]}
        source_bytes = json.dumps(lesson, indent=2).replace('    "screens"', '  "screens"').encode()
        for repo in self.repos:
            path = repo/self.source; path.parent.mkdir(parents=True); path.write_bytes(source_bytes)
        (self.batch/'mapping.json').write_text(json.dumps([{'key':'example','sourceFile':self.source,'title':'Titel'}]))
        self.binding = {'lessonId':'example','sourceSha256':verifier.mp3.candidate.digest(source_bytes),'scriptSha256':'b'*64,'reviewArtifactSha256':'c'*64}
        self.context = {'proofSha256':'a'*64,'choicesSha256':'b'*64,'modelBaselineSha256':'c'*64}
        self.recognize = lambda _: (self.f.words,self.f.words)
        self.check = lambda:self.f.checked
        self.post = verifier.mp3.run(self.f.episode,self.f.checked,self.audio,self.proof,self.f.root/'post',self.recognize,self.check,self.context)
        self.post_proof = self.f.root/'post/proof.json'; self.post_sha = verifier.pcm.digest(self.post_proof)
        self.checked_path = lambda repo,path,tree: repo/path
        verifier.mp3.candidate.create(self.f.root/'candidate',self.batch,self.binding,self.f.episode,self.f.checked,
             self.f.root/'post/audio.mp3',self.post['mp3Sha256'],{'duration':self.post['freshAnalysis']['duration'],'proofSha256':self.post_sha},
             self.repos,self.checked_path,self.check)
        self.candidate = self.f.root/'candidate/candidate.json'; self.candidate_sha = verifier.pcm.digest(self.candidate)
    def tearDown(self): self.f.tearDown()
    def check_candidate(self, recognize=None, check=None):
        return verifier.verify(self.candidate,self.candidate_sha,self.post_proof,self.post_sha,self.f.episode,self.f.checked,self.audio,
                self.proof,self.batch,self.binding,self.repos,self.checked_path,recognize or self.recognize,check or self.check,self.context,self.f.root)
    def test_reconstruct_with_fresh_inference_and_bound_source_links(self):
        self.assertTrue(self.check_candidate()['reconstructed'])
        txt = next((self.f.root/'candidate').glob('*.txt')).read_text()
        self.assertIn('Institut: https://example.org/ref',txt)
    def test_fresh_reconstruction_feeds_flat_snapshot_publisher(self):
        result=self.check_candidate()
        snapshot=verifier.snapshot_candidate(self.candidate,self.candidate_sha,self.post_proof,self.post_sha)
        public=self.f.root/'flat-public'; public.mkdir()
        def recheck():
            if verifier.snapshot_candidate(self.candidate,self.candidate_sha,self.post_proof,self.post_sha)!=snapshot or self.check()!=self.f.checked:
                raise ValueError('changed')
        published=verifier.flat_installer.publish(snapshot[2],snapshot[3],result,public,self.f.root/'flat.patch',recheck)
        self.assertEqual((public/published['audio']).read_bytes(),snapshot[3]['audio.mp3'])
        self.assertEqual((public/published['transcript']).read_bytes(),snapshot[3]['transcript.txt'])
        self.assertIn(('/learning-audio/'+published['audio']).encode(),(self.f.root/'flat.patch').read_bytes())
    def test_reject_changed_transcript_and_rehashed_manifest(self):
        txt = next((self.f.root/'candidate').glob('*.txt')); txt.write_text('changed')
        record = json.loads(self.candidate.read_text()); record['artifacts'][txt.name] = verifier.pcm.digest(txt)
        self.candidate.write_text(json.dumps(record,ensure_ascii=False,indent=2)); self.candidate_sha = verifier.pcm.digest(self.candidate)
        with self.assertRaises(ValueError): self.check_candidate()
    def test_reject_negation_loss_and_changed_provenance(self):
        with self.assertRaises(ValueError): self.check_candidate(lambda _: (self.f.words,self.f.words[1:]))
        with self.assertRaises(ValueError): self.check_candidate(check=lambda:{})
    def test_reject_source_change_and_postproof_change(self):
        (self.repos[1]/self.source).write_text('{}')
        with self.assertRaises(ValueError): self.check_candidate()
        self.post_proof.write_text('{}')
        with self.assertRaises(ValueError): self.check_candidate()
    def test_candidate_and_artifacts_never_use_unpinned_path_reads(self):
        # Mimic swap-and-restore during separate path reads: old code could
        # digest clean bytes, parse forged bytes, then see clean bytes again.
        original=Path.read_bytes; targets={self.candidate,self.post_proof}
        targets.update(self.candidate.parent/name for name in ('audio.mp3','transcript.txt','manifest.json','metadata.patch'))
        unexpected=[]
        def unstable(path):
            if path in targets:
                unexpected.append(path)
                return b'{"forged":true}'
            return original(path)
        with patch.object(Path,'read_bytes',unstable):
            self.assertTrue(self.check_candidate()['reconstructed'])
        self.assertEqual(unexpected,[])

    def test_snapshot_detects_mutation_before_final_recheck(self):
        target=self.candidate.parent/'transcript.txt'; original=target.read_bytes()
        def mutate():
            target.write_bytes(b'changed')
            return self.f.checked
        with self.assertRaises(ValueError): self.check_candidate(check=mutate)
        target.write_bytes(original)

    def test_fresh_verify_snapshot_publish_under_same_lock(self):
        public = self.f.root/'public'; public.mkdir()
        with (self.f.root/'test.lock').open('w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            record = self.check_candidate()
            snapshot = verifier.snapshot_candidate(self.candidate,self.candidate_sha,self.post_proof,self.post_sha)
            def check():
                if verifier.snapshot_candidate(self.candidate,self.candidate_sha,self.post_proof,self.post_sha) != snapshot:
                    raise ValueError('snapshot changed')
                if self.check() != self.f.checked: raise ValueError('provenance changed')
            result = verifier.installer.publish(self.candidate,self.candidate_sha,record,public,self.f.root/'patch',check)
            bundle = public/result['bundleName']
            self.assertEqual((bundle/'audio.mp3').read_bytes(), snapshot[3]['audio.mp3'])
            self.assertEqual((bundle/'transcript.txt').read_bytes(), snapshot[3]['transcript.txt'])
            self.assertEqual(json.loads((bundle/'ready.json').read_bytes())['manifestSha256'], result['bundleName'][7:])
            self.assertEqual((self.f.root/'patch').read_bytes(), snapshot[3]['metadata.patch'])

    def test_fresh_asr_failure_never_reaches_publication(self):
        public = self.f.root/'public'; public.mkdir()
        with (self.f.root/'test.lock').open('w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(ValueError):
                record = self.check_candidate(lambda _: (self.f.words,self.f.words[1:]))
                verifier.installer.publish(self.candidate,self.candidate_sha,record,public,self.f.root/'patch',lambda:None)
        self.assertEqual(list(public.iterdir()), [])
        self.assertFalse((self.f.root/'patch').exists())


if __name__ == '__main__': unittest.main()
