import importlib.util
import json
import math
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

scripts = Path(__file__).resolve().parents[1] / 'scripts'; sys.path.insert(0, str(scripts))
spec = importlib.util.spec_from_file_location('retake_evidence', scripts / 'verify-new-lesson-retake-evidence.py')
tool = importlib.util.module_from_spec(spec); spec.loader.exec_module(tool)


class RetakeEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.audio = self.root / 'original.mp3'
        with wave.open(str(self.audio), 'wb') as w:
            w.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
            w.writeframes(b''.join(struct.pack('<h', int(9000 * math.sin(i * .1)) if 1600 <= i < 11200 else 0) for i in range(12800)))
        self.text = 'Diese drei Wörter werden nicht einfach als Zahl verändert.'
        self.episode = {'turns': [{'type': 'speech', 'speaker': 'host', 'text': self.text}]}
        self.timeline = [{'turn': 0, 'text': self.text, 'start_s': 0, 'end_s': .8}]
        self.provenance = {'lessonId': 'a/b/c', 'sourceBindingSha256': 'a' * 64, 'segmentReviewSha256': 'b' * 64}
        self.mapping = [{'sourceTurn': 2, 'sourceClipSha256': 'c' * 64, 'firstTurn': 0, 'endTurn': 1,
                         'replacementText': self.text, 'beforeText': self.text, 'editorialRevision': None}]
        self.inputs = {'audioSha256': self.audio}; self.args = SimpleNamespace(model_baseline=self.root / 'model.json',
            model_baseline_sha256='d' * 64, retake_pins_sha256='e' * 64)
        self.clip = self.root / 'turn-0000.wav'
        tool.retake.fleet.command(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1', '-ss', '0', '-t', '0.8', '-i', str(self.audio),
            '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', str(self.clip)])
        samples = tool.retake.fleet.samples(self.audio); quiet = tool.retake.fleet.cleanup.quiet_intervals(samples, minimum=.01)
        duration = len(samples) / 16000; gaps = tool.retake.check_quiet(quiet, duration, self.timeline)
        clip_samples = tool.retake.fleet.samples(self.clip); clip_quiet = tool.retake.fleet.cleanup.quiet_intervals(clip_samples, minimum=.01)
        words = [{'word': x, 'start': i * .06, 'end': i * .06 + .05} for i, x in enumerate(self.text.split())]
        self.proof = {'turn': 0, 'sourceTurn': 2, 'sourceLessonId': 'a/b/c', 'text': self.text,
                      'sourceClipSha256': 'c' * 64, 'sourceBindingSha256': 'a' * 64, 'segmentReviewSha256': 'b' * 64,
                      'editorialRevision': None, 'clipSha256': tool.digest(self.clip), 'sourceStart': 0, 'sourceEnd': .8,
                      'diagnosticPassed': True, 'releaseApproved': False, 'humanListeningReview': False, 'audioEdits': [],
                      'duration': .8, 'quietIntervals': clip_quiet, 'whisperWords': words, 'parakeetWords': words}
        self.proof_path = self.root / 'turn-0000-proof.json'; self.summary_path = self.root / 'results.json'
        self.summary = {'schema': 'new-lesson-turn-retake-review-v1', 'reviewKind': 'lesson-turn-retake',
                        'releaseApproved': False, 'adoptionAllowed': False, 'humanListeningReview': False,
                        'sourceLessonId': 'a/b/c', 'sourceBindingSha256': 'a' * 64, 'sourceSegmentReviewSha256': 'b' * 64,
                        'retakeInputSha256': {'audioSha256': tool.digest(self.audio)}, 'retakePinsSha256': 'e' * 64,
                        'modelBaselineSha256': 'd' * 64, 'wholeDuration': duration, 'wholeQuietIntervals': quiet, 'timelineGaps': gaps,
                        'turnProofs': [{'turn': 0, 'sourceTurn': 2, 'clipSha256': tool.digest(self.clip), 'diagnosticPassed': True}]}
        self.save()

    def tearDown(self): self.tmp.cleanup()
    def save(self):
        self.proof_path.write_text(json.dumps(self.proof)); self.proof_path.chmod(0o600)
        self.summary['turnProofs'][0]['proofSha256'] = tool.digest(self.proof_path)
        self.summary_path.write_text(json.dumps(self.summary)); self.summary_path.chmod(0o600)
    def verify(self, source_turn=2):
        state = (self.episode, self.mapping, self.provenance, self.timeline, self.root, self.inputs)
        with patch.object(tool.retake, 'PRIVATE', self.root), patch.object(tool.retake, 'verify_retake', return_value=state), \
             patch.object(tool.retake.live, 'verify_model_baseline'):
            return tool.verify(self.args, self.summary_path, tool.digest(self.summary_path), source_turn)

    def test_valid_chunk_is_diagnostic_only(self):
        r = self.verify(); self.assertFalse(r['releaseApproved']); self.assertEqual(r['chunks'][0]['text'], self.text)

    def test_selective_requires_full_individual_proof_and_rejects_failed_chunk(self):
        self.summary['schema'] = 'new-lesson-turn-retake-selective-review-v1'; self.save()
        self.assertFalse(self.verify()['adoptionAllowed'])
        self.summary['turnProofs'][0]['diagnosticPassed'] = False; self.save()
        with self.assertRaises(ValueError): self.verify()

    def test_extra_tail_negation_timestamp_and_revisions_rejected(self):
        no_negation = [w for w in self.proof['parakeetWords'] if w['word'] != 'nicht']
        extra_tail = self.proof['parakeetWords'] + [{'word': 'Zusatz.', 'start': .65, 'end': .7}]
        for key, value in [('parakeetWords', self.proof['parakeetWords'][:-1]), ('parakeetWords', no_negation),
                           ('parakeetWords', extra_tail), ('audioEdits', ['cut']),
                           ('sourceEnd', .7), ('editorialRevision', {'unapproved': True})]:
            old = self.proof[key]; self.proof[key] = value; self.save()
            with self.subTest(key=key), self.assertRaises(ValueError): self.verify()
            self.proof[key] = old

    def test_clip_summary_and_quiet_mutations_rejected(self):
        self.summary['wholeQuietIntervals'] = []; self.save()
        with self.assertRaises(ValueError): self.verify()
        self.summary['wholeQuietIntervals'] = tool.retake.fleet.cleanup.quiet_intervals(tool.retake.fleet.samples(self.audio), minimum=.01)
        self.save(); self.clip.write_bytes(b'tampered')
        with self.assertRaises(ValueError): self.verify()

    def test_scoped_variant_preserves_negation_numbers_tail_and_timing(self):
        proposal_path=self.root/'variant.json'
        proposal={'resultSha256':'f'*64,'proofSha256':'a'*64,'clipSha256':'b'*64,'sourceTurn':12,'retakeTurn':5,
                  'expectedText':'Nicht einen Ton hören zwei Menschen.',
                  'proposedOperation':{'model':'parakeet','zeroBasedTokenIndex':1,'from':'ein','to':'einen','count':1}}
        proposal_path.write_text(json.dumps(proposal))
        expected=proposal['expectedText'].split()
        words=[{'word':x,'start':i*.1,'end':i*.1+.09} for i,x in enumerate(expected)]
        other=[dict(x) for x in words]; other[1]['word']='ein'
        proof={'text':proposal['expectedText'],'whisperWords':words,'parakeetWords':other}
        ref={'proofSha256':'a'*64,'clipSha256':'b'*64}
        case=('a'*64,'b'*64,tool.digest(proposal_path),'parakeetWords',1,'ein','einen')
        with patch.object(tool,'SCHALL_RESULT','f'*64), patch.object(tool,'SCHALL_VARIANTS',{(12,5):case}):
            normalized=tool.scoped_words('f'*64,12,5,ref,proof,proposal_path)
            self.assertTrue(tool.retake.exact(proof['text'],normalized['parakeetWords'],1.0))
            self.assertEqual(proof['parakeetWords'][1]['word'],'ein')
            for index,changed in [(0,'Doch'),(4,'drei'),(5,'Zusatz.')]:
                altered=[dict(x) for x in normalized['parakeetWords']]; altered[index]['word']=changed
                self.assertFalse(tool.retake.exact(proof['text'],altered,1.0))
            altered=[dict(x) for x in normalized['parakeetWords']]; altered[2]['end']=2
            self.assertFalse(tool.retake.exact(proof['text'],altered,1.0))
            with self.assertRaises(ValueError): tool.scoped_words('e'*64,12,5,ref,proof,proposal_path)
            with self.assertRaises(ValueError): tool.scoped_words('f'*64,12,6,ref,proof,proposal_path)
            proposal_path.write_text('{}')
            with self.assertRaises(ValueError): tool.scoped_words('f'*64,12,5,ref,proof,proposal_path)

    def test_computer_two_model_variant_is_exactly_scoped(self):
        proposal_path=self.root/'variant.json'
        proposal={'resultSha256':'f'*64,'proofSha256':'a'*64,'clipSha256':'b'*64,'sourceTurn':19,'retakeTurn':16,
                  'expectedText':'Erkläre nicht zwei Dinge.',
                  'proposedOperations':[{'model':m,'zeroBasedTokenIndex':0,'from':'erklär','to':'erkläre','count':1} for m in ('whisper','parakeet')]}
        proposal_path.write_text(json.dumps(proposal)); ref={'proofSha256':'a'*64,'clipSha256':'b'*64}
        words=[{'word':x,'start':i*.1,'end':i*.1+.09} for i,x in enumerate(['Erklär','nicht','zwei','Dinge.'])]
        proof={'text':proposal['expectedText'],'whisperWords':[dict(x) for x in words],'parakeetWords':[dict(x) for x in words]}
        case=('a'*64,'b'*64,tool.digest(proposal_path),[('whisperWords',0,'Erklär','Erkläre'),('parakeetWords',0,'Erklär','Erkläre')])
        with patch.object(tool,'COMPUTER_RESULT','f'*64), patch.object(tool,'COMPUTER_VARIANTS',{(19,16):case}):
            result=tool.scoped_words('f'*64,19,16,ref,proof,proposal_path)
            for model in ('whisperWords','parakeetWords'):
                self.assertTrue(tool.retake.exact(proof['text'],result[model],1))
                for i,token in ((1,'doch'),(2,'drei'),(3,'Extra')):
                    altered=[dict(x) for x in result[model]]; altered[i]['word']=token
                    self.assertFalse(tool.retake.exact(proof['text'],altered,1))
                altered=[dict(x) for x in result[model]]; altered[2]['end']=2
                self.assertFalse(tool.retake.exact(proof['text'],altered,1))
            self.assertEqual(proof['whisperWords'][0]['word'],'Erklär')
            with self.assertRaises(ValueError): tool.scoped_words('e'*64,19,16,ref,proof,proposal_path)
            with self.assertRaises(ValueError): tool.scoped_words('f'*64,19,15,ref,proof,proposal_path)
            changed=dict(ref,clipSha256='c'*64)
            with self.assertRaises(ValueError): tool.scoped_words('f'*64,19,16,changed,proof,proposal_path)
            proposal_path.write_text('{}')
            with self.assertRaises(ValueError): tool.scoped_words('f'*64,19,16,ref,proof,proposal_path)

    def test_editorial_index_binds_one_observation_without_changing_raw_asr(self):
        path=self.root/'index.json'; proposal_path=self.root/'variant.json'
        operations=[['whisperWords',0,'Reaktionen,','Reaktion,'],['parakeetWords',0,'Reaktionen,','Reaktion,']]
        proposal={'resultSha256':'f'*64,'proofSha256':'a'*64,'clipSha256':'b'*64,'sourceTurn':17,'retakeTurn':20,
                  'expectedText':'Reaktion, Edukte und Produkte.',
                  'proposedOperations':[{'model':m.removesuffix('Words'),'zeroBasedTokenIndex':i,
                                        'from':a.lower(),'to':b.lower(),'count':1} for m,i,a,b in operations]}
        proposal_path.write_text(json.dumps(proposal)); proposal_path.chmod(0o600)
        row={'resultSha256':'f'*64,'proofSha256':'a'*64,'clipSha256':'b'*64,'proposalSha256':tool.digest(proposal_path),
             'sourceTurn':17,'retakeTurn':20,'approved':True,'reason':'Only number-neutral term-list inflection; context checked.',
             'operations':operations}
        path.write_text(json.dumps({'schema':'editorial-audio-variants-v1','cases':[row]}));path.chmod(0o600)
        words=[{'word':x,'start':i*.1,'end':i*.1+.09} for i,x in enumerate('Reaktionen, Edukte und Produkte.'.split())]
        proof={'text':proposal['expectedText'],'whisperWords':[dict(w) for w in words],'parakeetWords':[dict(w) for w in words]}
        with patch.object(tool,'SCOPED_REVIEW_INDEX',path):
            result=tool.scoped_words('f'*64,17,20,{'proofSha256':'a'*64,'clipSha256':'b'*64},proof,proposal_path)
            self.assertEqual(result['whisperWords'][0]['word'],'Reaktion,')
            self.assertEqual(proof['whisperWords'][0]['word'],'Reaktionen,')
            self.assertIsNone(tool.variant_case('e'*64,17,20))
            self.assertIsNone(tool.variant_case('f'*64,18,20))
            path.chmod(0o644)
            with self.assertRaises(ValueError):tool.variant_case('f'*64,17,20)

    def test_editorial_operation_cannot_change_number_or_negation(self):
        proposal_path=self.root/'variant.json'
        for before,after in [('zwei','drei'),('nicht','doch')]:
            ops=[['whisperWords',0,before,after]]
            proposal={'resultSha256':'f'*64,'proofSha256':'a'*64,'clipSha256':'b'*64,'sourceTurn':1,'retakeTurn':2,
                      'expectedText':after+' Wörter.',
                      'proposedOperations':[{'model':'whisper','zeroBasedTokenIndex':0,'from':before,'to':after,'count':1}]}
            proposal_path.write_text(json.dumps(proposal))
            proof={'text':proposal['expectedText'],'whisperWords':[{'word':before,'start':0,'end':.1}],
                   'parakeetWords':[{'word':after,'start':0,'end':.1}]}
            case=('a'*64,'b'*64,tool.digest(proposal_path),ops)
            with patch.object(tool,'variant_case',return_value=case), self.assertRaisesRegex(ValueError,'number or polarity'):
                tool.scoped_words('f'*64,1,2,{'proofSha256':'a'*64,'clipSha256':'b'*64},proof,proposal_path)


if __name__ == '__main__': unittest.main()
