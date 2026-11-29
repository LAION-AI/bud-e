import copy
import importlib.util
from pathlib import Path
import unittest

here = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('whole_source_fixture', here / 'podcastLessonSpliceRender_test.py')
fixture = importlib.util.module_from_spec(spec); spec.loader.exec_module(fixture)
audit = fixture.renderer.audit


class WholeSourceEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SpliceRenderTest('test_mixed_real_audio_and_declared_pause'); self.f.setUp()

    def tearDown(self): self.f.tearDown()

    def test_quiet_boundary_timestamp_smearing_does_not_drop_any_word(self):
        words = copy.deepcopy(self.f.words); words[2]['start'] = 2.88
        timeline = [{'turn':0,'sourceTurn':0,'start_s':0.,'end_s':1.,'text':'Nicht drei.',
                     'clipSha256':self.f.checked['clips'][0]['clipSha256']},
                    {'turn':2,'sourceTurn':2,'start_s':3.,'end_s':4.,'text':'Vier Katzen.',
                     'clipSha256':self.f.checked['clips'][1]['chunks'][0]['clipSha256']}]
        result = audit.evaluate(self.f.episode,timeline,4.,[[0.,.2],[.8,3.2],[3.8,4.]],words,words,
                                verified_sources=self.f.checked)
        self.assertEqual(result['wordCounts'],[[2,2],[2,2]])
        self.assertEqual(words[2]['start'],2.88)

    def long_fixture(self):
        tokens = ['begriff'+chr(97+i//26)+chr(97+i%26) for i in range(49)] + ['schlusswort']
        text = ' '.join(tokens)
        words = [{'word':w,'start':.2+i*.01,'end':.208+i*.01} for i,w in enumerate(tokens)]
        first = self.f.checked['clips'][0]
        checked = {'sourceBindingSha256':'a'*64,'clips':[{**first,'text':text}]}
        timeline = [{'turn':0,'sourceTurn':0,'start_s':0.,'end_s':1.,'text':text,'clipSha256':first['clipSha256']}]
        episode = {'turns':[{'type':'speech','text':text}]}
        return episode,timeline,checked,words

    def test_only_minor_secondary_decoder_drift_with_exact_primary_and_immutable_sources(self):
        episode,timeline,checked,words = self.long_fixture()
        secondary = copy.deepcopy(words); secondary[10]['word'] += 'en'
        result = audit.evaluate(episode,timeline,1.,[[0.,.2],[.8,1.]],words,secondary,verified_sources=checked)
        self.assertEqual(result['wholeRecognizers'][0]['exactAfterScopedDecisions'],True)
        self.assertEqual(result['wholeRecognizers'][1]['relativeDistance'],.02)
        self.assertEqual(secondary[10]['word'],words[10]['word']+'en')
        with self.assertRaises(ValueError):
            audit.evaluate(episode,timeline,1.,[[0.,.2],[.8,1.]],secondary,secondary,verified_sources=checked)

    def test_numbers_negations_extra_tails_and_modified_source_bytes_stay_blocked(self):
        episode,timeline,checked,words = self.long_fixture()
        for replacement in ('nicht','zwei'):
            altered = copy.deepcopy(words); altered[10]['word'] = replacement
            with self.subTest(replacement=replacement),self.assertRaises(ValueError):
                audit.evaluate(episode,timeline,1.,[[0.,.2],[.8,1.]],words,altered,verified_sources=checked)
        tail = words + [{'word':'Zusatz','start':.72,'end':.75}]
        with self.assertRaises(ValueError):
            audit.evaluate(episode,timeline,1.,[[0.,.2],[.8,1.]],words,tail,verified_sources=checked)
        self.f.clips[0].write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'source clip changed'):
            audit.evaluate(episode,timeline,1.,[[0.,.2],[.8,1.]],words,words,verified_sources=checked)


if __name__ == '__main__': unittest.main()
