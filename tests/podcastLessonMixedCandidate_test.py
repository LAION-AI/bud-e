import importlib.util
import json
import hashlib
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('mixed_candidate_test', Path(__file__).resolve().parents[1] / 'scripts/stage-new-lesson-mixed-private.py')
candidate = importlib.util.module_from_spec(spec); spec.loader.exec_module(candidate)


class CandidateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name); self.root.chmod(0o700)
        self.repos = [self.root/'a', self.root/'b']; self.batch = self.root/'batch'; self.batch.mkdir()
        self.source = 'learning-paths/physik/01-example.json'
        for repo in self.repos:
            path = repo / self.source; path.parent.mkdir(parents=True)
            path.write_text('{\n  "screens": []\n}\n')
        (self.batch/'mapping.json').write_text(json.dumps([{'key':'example','sourceFile':self.source,'title':'Beispiel'}]))
        self.audio = self.root/'audio.mp3'; self.audio.write_bytes(b'example-audio')
        self.binding = {'lessonId':'example', 'sourceSha256':candidate.digest((self.repos[0]/self.source).read_bytes()),
                        'scriptSha256':'b'*64, 'reviewArtifactSha256':'c'*64}
        self.episode = {'turns':[{'type':'speech','speaker':'host','text':'Vorher.'}]}
        self.checked = {'clips':[{'turn':0,'text':'Nachher.'}]}
        self.evidence = {'duration':1.0,'proofSha256':'d'*64}
    def tearDown(self): self.tmp.cleanup()
    def run_create(self, name, check=None):
        return candidate.create(self.root/name, self.batch, self.binding, self.episode, self.checked, self.audio,
                                candidate.digest(self.audio.read_bytes()), self.evidence, self.repos,
                                lambda repo, path, tree: repo/path, check or (lambda:self.checked))
    def test_exact_private_proposal_and_revision_transcript(self):
        result = self.run_create('out'); self.assertFalse(result['releaseApproved'])
        names = result['artifacts']; txt = next(x for x in names if x.endswith('.txt'))
        manifest=(self.root/'out'/'manifest.json').read_bytes()
        self.assertEqual(manifest,json.dumps({'audioSha256':result['artifacts']['audio.mp3'],
            'transcriptSha256':result['artifacts']['transcript.txt']},sort_keys=True,separators=(',',':')).encode())
        self.assertEqual(result['bundleName'],'bundle-'+hashlib.sha256(manifest).hexdigest())
        self.assertEqual(result['metadata']['src'],'/learning-audio/'+result['bundleName']+'/audio.mp3')
        self.assertEqual(result['metadata']['transcript'],'/learning-audio/'+result['bundleName']+'/transcript.txt')
        self.assertIn('Nachher.', (self.root/'out'/txt).read_text())
        self.assertEqual(len([x for x in (self.root/'out/metadata.patch').read_text().splitlines() if x.startswith('*** Update File:')]), 2)
        self.assertNotIn('podcast', (self.repos[0]/self.source).read_text())
    def test_transcript_change_changes_bundle(self):
        a=self.run_create('one')
        self.checked['clips'][0]['text']='Andere Fassung.'
        b=self.run_create('two')
        self.assertNotEqual(a['bundleName'],b['bundleName'])
    def test_source_mismatch_and_unverified_changes_fail(self):
        (self.repos[1]/self.source).write_text('{}')
        with self.assertRaises(ValueError): self.run_create('different')
        (self.repos[1]/self.source).write_bytes((self.repos[0]/self.source).read_bytes())
        with self.assertRaises(ValueError): self.run_create('changed', lambda:{})
        self.assertFalse((self.root/'changed').exists())
    def test_existing_podcast_and_existing_output_fail(self):
        for repo in self.repos: (repo/self.source).write_text('{"podcast": null,\n  "screens": []\n}')
        self.binding['sourceSha256'] = candidate.digest((self.repos[0]/self.source).read_bytes())
        with self.assertRaises(ValueError): self.run_create('existing')


if __name__ == '__main__': unittest.main()
