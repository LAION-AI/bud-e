import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('flat',Path(__file__).resolve().parents[1]/'scripts/publish-new-lesson-flat-assets.py')
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

class FlatTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.public=self.root/'public'; self.public.mkdir()
        self.olda='/learning-audio/bundle-example/audio.mp3'; self.oldt='/learning-audio/bundle-example/transcript.txt'
        p=('*** Begin Patch\n'+''.join('*** Update File: /tmp/repo'+str(i)+'/lesson.json\n@@\n-old\n+'+self.olda+' '+self.oldt+'\n' for i in (1,2))+'*** End Patch\n').encode()
        self.data={'audio.mp3':b'mp3','transcript.txt':b'transcript','manifest.json':b'manifest','metadata.patch':p}
        self.record={'artifacts':{n:m.sha(v) for n,v in self.data.items()},'metadata':{'src':self.olda,'transcript':self.oldt}}
        self.verified={'reconstructed':True,'candidateSha256':'a'*64}
    def tearDown(self): self.tmp.cleanup()
    def publish(self,check=lambda:None): return m.publish(self.record,self.data,self.verified,self.public,self.root/'patch',check)
    def test_success_flat_patch_and_no_replace(self):
        r=self.publish(); p=(self.root/'patch').read_text()
        self.assertIn('/learning-audio/'+r['audio'],p); self.assertIn('/learning-audio/'+r['transcript'],p)
        self.assertEqual((self.public/r['audio']).read_bytes(),b'mp3')
        self.assertEqual((self.public/r['transcript']).read_bytes(),b'transcript')
        with self.assertRaises(ValueError): self.publish()
    def test_partial_failure_retains_orphan_without_patch(self):
        real=m.os.link
        def fail(src,dst,*a,**kw):
            if dst.endswith('.txt'): raise OSError('fault')
            return real(src,dst,*a,**kw)
        with patch.object(m.os,'link',side_effect=fail):
            with self.assertRaises(OSError): self.publish()
        self.assertEqual((self.public/('sha256-'+m.sha(b'mp3')+'.mp3')).read_bytes(),b'mp3')
        self.assertFalse((self.root/'patch').exists())
        result=self.publish()
        self.assertEqual((self.public/result['audio']).read_bytes(),b'mp3')
        self.assertTrue((self.root/'patch').is_file())
    def test_mutation_before_patch_fails_closed(self):
        calls=0
        def mutate():
            nonlocal calls
            calls+=1
            if calls==3: raise ValueError('changed evidence')
        with self.assertRaises(ValueError): self.publish(mutate)
        self.assertFalse((self.root/'patch').exists())
    def test_foreign_asset_never_overwritten(self):
        path=self.public/('sha256-'+m.sha(b'mp3')+'.mp3');path.write_bytes(b'foreign')
        with self.assertRaises(ValueError): self.publish()
        self.assertEqual(path.read_bytes(),b'foreign'); self.assertFalse((self.root/'patch').exists())
    def test_existing_symlink_and_concurrent_foreign_asset_rejected(self):
        path=self.public/('sha256-'+m.sha(b'mp3')+'.mp3')
        foreign=self.root/'foreign'; foreign.write_bytes(b'mp3'); path.symlink_to(foreign)
        with self.assertRaises(OSError): self.publish()
        self.assertTrue(path.is_symlink()); self.assertFalse((self.root/'patch').exists())
        path.unlink()
        real=m.os.link
        def race(src,dst,*a,**kw):
            if dst.endswith('.mp3'): path.write_bytes(b'foreign')
            return real(src,dst,*a,**kw)
        with patch.object(m.os,'link',side_effect=race):
            with self.assertRaises(ValueError): self.publish()
        self.assertEqual(path.read_bytes(),b'foreign'); self.assertFalse((self.root/'patch').exists())
