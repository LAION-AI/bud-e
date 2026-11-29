"""Offline submission recovery and faithful edited transcripts. No provider calls."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
def module(name,file):
    spec=importlib.util.spec_from_file_location(name,ROOT/'scripts'/file)
    result=importlib.util.module_from_spec(spec);spec.loader.exec_module(result);return result
client=module('production_client','produce-learning-podcasts.py')
release=module('production_release','release-learning-podcast.py')
class Response(io.BytesIO):
    def __init__(self,data):super().__init__(json.dumps(data).encode())

class SubmissionTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='podcast-recovery-')
        self.work=Path(self.temp.name);self.folder=self.work/'batch-1';self.folder.mkdir()
        (self.folder/'episode.json').write_text(json.dumps({'version':'1.0','turns':[]}))
        self.work_patch=patch.object(client,'WORK',self.work);self.work_patch.start()
        self.out=contextlib.redirect_stdout(io.StringIO());self.out.__enter__()
    def tearDown(self):self.out.__exit__(None,None,None);self.work_patch.stop();self.temp.cleanup()
    def test_lost_response_uses_same_known_session_and_idempotency_key(self):
        calls=[]
        def fake(opener,path,data=None,headers=None,**kwargs):
            if path=='/v1/validate':return Response({'valid':True})
            pending=json.loads((self.folder/'submission.local.json').read_text())
            self.assertTrue(pending['cookies']);calls.append(headers)
            if len(calls)==1:raise urllib.error.URLError('Lost reply')
            return Response({'job_id':'test-job','job_token':'test-token'})
        with patch.object(client,'request',side_effect=fake):
            with self.assertRaises(urllib.error.URLError):client.operate('submit',1)
            client.operate('recover',1)
        self.assertEqual(calls[0],calls[1])
        self.assertEqual((self.folder/'receipt.local.json').stat().st_mode&0o777,0o600)
    def test_429_retains_request_and_honors_retry_after(self):
        def fake(opener,path,data=None,headers=None,**kwargs):
            if path=='/v1/validate':return Response({'valid':True})
            raise urllib.error.HTTPError('https://example.invalid',429,'busy',{'Retry-After':'60'},io.BytesIO(b'{"detail":"Rate limit"}'))
        with patch.object(client,'request',side_effect=fake) as request,patch.object(client.time,'time',return_value=1000):
            client.operate('submit',1)
            self.assertFalse((self.folder/'receipt.local.json').exists())
            failure=json.loads((self.folder/'submission-error.local.json').read_text());self.assertEqual(failure['retryAt'],1060)
            with self.assertRaisesRegex(RuntimeError,'Retry-After'):client.operate('recover',1)
            self.assertEqual(request.call_count,2)
    def test_changed_episode_and_uncertain_missing_session_cannot_duplicate(self):
        pending={'base':client.BASE,'digest':'wrong','cookies':[]}
        (self.folder/'submission.local.json').write_text(json.dumps(pending))
        with patch.object(client,'request') as request:
            with self.assertRaisesRegex(RuntimeError,'exact original'):client.operate('recover',1)
            self.assertFalse(request.called)
            pending['digest']=client.hashlib.sha256((self.folder/'episode.json').read_bytes()).hexdigest()
            (self.folder/'submission.local.json').write_text(json.dumps(pending))
            with self.assertRaisesRegex(RuntimeError,'outcome uncertain'):client.operate('recover',1)
            self.assertFalse(request.called)
    def test_abandoned_requests_are_not_requeued(self):
        (self.folder/'abandoned.local.json').write_text('{}')
        with patch.object(client,'request') as request:
            with self.assertRaisesRegex(RuntimeError,'abandoned'):client.operate('recover',1)
            self.assertFalse(request.called)
    def test_new_preparations_use_eight_candidates_and_cannot_overwrite_receipts(self):
        source=self.work/'lessons';source.mkdir()
        scripts=self.work/'scripts';scripts.mkdir()
        lesson={'key':'sample','title':{'de':'Beispiel'},'screens':[{'title':{'de':'Start'}}]}
        (source/'sample.json').write_text(json.dumps(lesson))
        (scripts/'01-sample.json').write_text(json.dumps({'pathFile':'sample.json','title':'Beispiel','coverage':{'screens':['Start']},'turns':['Dies ist eine kurze gut verständliche Erklärung für diesen Lernpfad.']}))
        config={'batches':[[1]],'subject':'informatik','module':'grundbildung','title':'Grundbildung'}
        with patch.object(client,'SOURCE',source),patch.object(client,'SCRIPTS',scripts),patch.object(client,'CONFIG',config),patch.object(client,'REPO',self.work):
            self.assertEqual(client.BEST_OF,8)
            client.prepare(1)
            self.assertEqual(json.loads((self.folder/'episode.json').read_text())['options']['best_of'],8)
            (self.folder/'receipt.local.json').write_text('{}')
            with self.assertRaisesRegex(RuntimeError,'must not be overwritten'):client.prepare(1)
    def test_transcript_uses_explicitly_rewritten_recording_and_keeps_pause(self):
        old='Die bisherige Formulierung.'
        new='Eine verständlichere Formulierung.'
        episode={'turns':[{'type':'speech','speaker':'guest','text':old},{'type':'pause','duration_ms':2000}]}
        mapping={'firstTurn':0,'endTurn':2}
        row={'turn':0,'text':new,'originalText':old,'replacement':{'path':'reviewed.mp3'}}
        self.assertEqual(release.speech_lines(mapping,episode,[row]),['Stimme 2: '+new,'','[Denkpause: 2 Sekunden]',''])
        row.pop('replacement')
        with self.assertRaisesRegex(RuntimeError,'Unexplained'):release.speech_lines(mapping,episode,[row])

if __name__=='__main__':unittest.main()
