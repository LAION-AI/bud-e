import copy
import importlib.util
import unittest
from pathlib import Path

spec=importlib.util.spec_from_file_location('lesson_splice_plan',Path(__file__).resolve().parents[1]/'scripts/plan-new-lesson-splice.py')
plan=importlib.util.module_from_spec(spec);spec.loader.exec_module(plan)


class SplicePlanTest(unittest.TestCase):
    def setUp(self):
        self.episode={'language':'de','options':{'best_of':8},'turns':[
            {'type':'speech','speaker':'host','text':'Ein erster Satz bleibt hier vollständig.'},
            {'type':'pause','duration_ms':2000},
            {'type':'speech','speaker':'guest','text':'Ein zweiter Satz bleibt ebenfalls vollständig.'}]}
        self.rows=[{'turn':0,'text':self.episode['turns'][0]['text'],'passed':True,'clipSha256':'a'*64},
                   {'turn':2,'text':self.episode['turns'][2]['text'],'passed':False,'clipSha256':'b'*64}]
        self.choices=[{'sourceTurn':0,'speaker':'host','origin':'original','sourceBindingSha256':'c'*64,
                       'sourceSegmentReviewSha256':'d'*64,'sourceClipSha256':'a'*64,
                       'clips':[{'text':self.rows[0]['text'],'clipSha256':'a'*64,'proofSha256':'e'*64,'frames':24000}]},
                      {'sourceTurn':2,'speaker':'guest','origin':'retake','sourceBindingSha256':'c'*64,
                       'sourceSegmentReviewSha256':'d'*64,'sourceClipSha256':'b'*64,'retakeReviewSha256':'f'*64,
                       'clips':[{'text':self.rows[1]['text'],'clipSha256':'1'*64,'proofSha256':'2'*64,'frames':48000}]}]
    def build(self,ep=None,rows=None,choices=None):
        return plan.structural_timeline(ep or self.episode,rows or self.rows,choices if choices is not None else self.choices,'c'*64,'d'*64)
    def test_contiguous_preserves_pause_and_never_passes(self):
        result=self.build();self.assertFalse(result['diagnosticPassed']);self.assertFalse(result['adoptionAllowed'])
        self.assertEqual([(x['startFrame'],x['endFrame']) for x in result['timeline']],[(0,24000),(24000,120000),(120000,168000)])
        self.assertEqual(result['timeline'][2]['speaker'],'guest')
    def test_missing_duplicate_reorder_and_speaker_rejected(self):
        for changes in ('missing','duplicate','reverse','speaker','binding','clip'):
            c=copy.deepcopy(self.choices)
            if changes=='missing':c.pop()
            if changes=='duplicate':c[1]['sourceTurn']=0
            if changes=='reverse':c.reverse()
            if changes=='speaker':c[1]['speaker']='host'
            if changes=='binding':c[1]['sourceBindingSha256']='a'*64
            if changes=='clip':c[1]['clips'][0]['clipSha256']='a'*64
            with self.assertRaises(ValueError):self.build(choices=c)
    def test_failed_original_and_revision_require_references(self):
        c=copy.deepcopy(self.choices);c[1].update(origin='original',clips=[{'text':self.rows[1]['text'],'clipSha256':'b'*64,'proofSha256':'e'*64,'frames':48000}])
        with self.assertRaises(ValueError):self.build(choices=c)
        c[1]['decisionSha256']='9'*64;self.assertFalse(self.build(choices=c)['diagnosticPassed'])
        c=copy.deepcopy(self.choices);c[1]['clips'][0]['text']='Ein anderer Text wurde hier eingesetzt.'
        with self.assertRaises(ValueError):self.build(choices=c)
        c[1]['revisionSha256']='8'*64;self.assertFalse(self.build(choices=c)['releaseApproved'])
    def test_wrong_pause_or_bad_frames_rejected(self):
        ep=copy.deepcopy(self.episode);ep['turns'][1]['duration_ms']=1000
        with self.assertRaises(ValueError):self.build(ep=ep)
        c=copy.deepcopy(self.choices);c[1]['clips'][0]['frames']=True
        with self.assertRaises(ValueError):self.build(choices=c)


if __name__=='__main__':unittest.main()
