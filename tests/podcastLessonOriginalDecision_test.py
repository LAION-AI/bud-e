import copy
import importlib.util
import sys
import unittest
from unittest import mock
from pathlib import Path

scripts=Path(__file__).resolve().parents[1]/'scripts';sys.path.insert(0,str(scripts))
spec=importlib.util.spec_from_file_location('lesson_original_decision',scripts/'verify-new-lesson-original-decision.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class OriginalDecisionTest(unittest.TestCase):
    def words(self,*tokens):return [{'word':w,'start':i*.2,'end':i*.2+.1} for i,w in enumerate(tokens)]
    def test_exact_scoped_correction_preserves_original(self):
        raw=self.words('Die','Seite','ist','eine','Schallquelle.')
        after=module.normalize(raw,[(1,'Seite','Saite')])
        self.assertEqual(raw[1]['word'],'Seite');self.assertEqual(after[1]['word'],'Saite')
        self.assertTrue(module.review.exact('Die Saite ist eine Schallquelle.',after))
        with self.assertRaises(ValueError):module.normalize(raw,[(1,'andere','Saite')])
        with self.assertRaises(ValueError):module.normalize(raw,[(99,'Seite','Saite')])
    def test_no_numeric_negation_or_other_word_waiver(self):
        raw=self.words('Nicht','drei','sondern','vier','Seite.')
        with self.assertRaises(ValueError):module.normalize(raw,[(0,'Nicht','Nur')])
        with self.assertRaises(ValueError):module.normalize(raw,[(1,'drei','sechs')])
        altered=module.normalize(raw,[(4,'Seite.','Saite.')])
        for text in ('Nicht drei sondern fünf Saite.','Drei sondern vier Saite.','Nicht drei sondern vier Wolke.'):
            self.assertFalse(module.review.exact(text,altered))
        extra=altered+self.words('Saite.')
        self.assertFalse(module.review.exact('Nicht drei sondern vier Saite.',extra))
    def test_only_three_fixed_cases_and_operation_lists(self):
        self.assertEqual(set(module.CASES),{0,2,10})
        self.assertEqual(module.CASES[10]['whisper'],[(10,'Herz.','Hertz.'),(13,'Herz','Hertz')])
        self.assertNotIn(1,module.CASES)

    def test_malformed_times_and_token_mutations_rejected(self):
        raw=self.words('Nicht','drei','sondern','vier','Seite.')
        for index,change in ((0,'Nur'),(1,'sechs'),(2,'und')):
            changed=copy.deepcopy(raw);changed[index]['word']=change
            normal=module.normalize(changed,[(4,'Seite.','Saite.')])
            self.assertNotEqual(module.r.review.recognition_tokens(normal)[0],module.r.review.tokens('Nicht drei sondern vier Saite.'))
        changed=copy.deepcopy(raw);changed[-1]['end']=-1
        with self.assertRaises(ValueError):module.normalize(changed,[(4,'Seite.','Saite.')])
        changed=raw+self.words('zusätzlich')
        self.assertNotEqual(module.r.review.recognition_tokens(changed)[0],module.r.review.tokens('Nicht drei sondern vier Seite.'))

    def test_unapproved_foreign_or_same_reviewer_rejected(self):
        common={'schema':'new-lesson-original-asr-decision-v1','approved':True,'independentReview':True,
                'authorId':'author','reviewerId':'reviewer','reason':'reason','turn':1}
        with self.assertRaisesRegex(ValueError,'scoped case'):module.verify(common,'.','missing','missing')
        for change in ({'independentReview':False},{'reviewerId':'author'},{'approved':False}):
            with self.assertRaisesRegex(ValueError,'reviewer'):
                module.verify(dict(common,turn=0,**change),'.','missing','missing')

    def test_wave_exact_cases_and_adversarial_tokens(self):
        self.assertEqual(set(module.WAVE_CASES),{10,24,31})
        for case in module.WAVE_CASES.values():
            for model in ('whisper','parakeet'):
                target=module.r.review.tokens(case['text'])
                self.assertTrue(target)
                for index,before,after in case[model]:
                    raw=self.words(*(['x']*index+[before]))
                    self.assertEqual(module.normalize(raw,[(index,before,after)])[index]['word'],after)
                    raw[index]['word']='anders'
                    with self.assertRaises(ValueError):module.normalize(raw,[(index,before,after)])
            for field in ('clip','decision','file'):
                self.assertRegex(case[field],r'^[0-9a-f]{64}$')
        for turn in (0,2,11,25,30,32):
            with self.assertRaisesRegex(ValueError,'scoped case'):
                module.verify({'schema':'independent-asr-variant-assessment-v1','turn':turn},'.','missing','missing')
        for turn in (10,24,31):
            with self.assertRaisesRegex(ValueError,'Pinned decision'):
                module.verify({'schema':'independent-asr-variant-assessment-v1','turn':turn},'.','missing','missing')

    def test_wave_decision_semantic_pin_rejects_all_mutations_before_io(self):
        decision={'schema':'independent-asr-variant-assessment-v1','turn':10,
                  'reviewerId':'reviewer','reason':'narrow',
                  'whisperOperations':[[5,'Herz.','Hertz.']], 'tail':'unchanged',
                  'sourceBindingSha256':'binding','sourceSegmentReviewSha256':'review',
                  'clipSha256':'clip','sourceSha256':'source','scriptSha256':'script'}
        case=dict(module.WAVE_CASES[10],decision=module.words_sha(decision))
        with mock.patch.dict(module.WAVE_CASES,{10:case}), mock.patch.object(module,'digest',return_value='wrong'):
            with self.assertRaisesRegex(ValueError,'Binding, lesson'):
                module.verify(decision,'.','missing','missing')
            for field,value in (('tail','extra'),('reason','changed'),('clipSha256','other'),
                                ('sourceBindingSha256','other'),('sourceSegmentReviewSha256','other'),
                                ('sourceSha256','other'),('scriptSha256','other'),
                                ('whisperOperations',[[5,'Herz.','nicht']])):
                changed=dict(decision,**{field:value})
                with self.subTest(field=field), self.assertRaisesRegex(ValueError,'Pinned decision'):
                    module.verify(changed,'.','missing','missing')


if __name__=='__main__':unittest.main()
