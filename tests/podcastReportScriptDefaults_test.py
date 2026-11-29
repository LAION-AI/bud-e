import copy
import importlib.util
from pathlib import Path
import sys
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('report_defaults_test', SCRIPTS / 'review-learning-podcasts.py')
review = importlib.util.module_from_spec(spec); spec.loader.exec_module(review)


class ReportDefaultsTest(unittest.TestCase):
    def setUp(self):
        self.episode = {'language': 'de', 'options': {'best_of': 8, 'temperature': 1, 'cfg': 2.5, 'seed': 4200},
                        'speakers': {'host': {'voice': 'reference_s1'}},
                        'turns': [{'type': 'speech', 'text': 'Nicht neunundneunzig, sondern neunundsiebzig.'}]}

    def test_only_documented_true_defaults_are_optional(self):
        report = copy.deepcopy(self.episode)
        report['options'].update(sidon_enhancement=True, voice_conversion=True, temperature=1.0)
        before = copy.deepcopy(report)
        self.assertTrue(review.report_script_matches(report, self.episode))
        self.assertEqual(report, before)
        for flag in ('sidon_enhancement', 'voice_conversion'):
            bad = copy.deepcopy(report); bad['options'][flag] = False
            self.assertFalse(review.report_script_matches(bad, self.episode))
            bad['options'][flag] = 1
            self.assertFalse(review.report_script_matches(bad, self.episode))

    def test_authored_explicit_values_remain_strict(self):
        for flag in ('sidon_enhancement', 'voice_conversion'):
            for value in (False, True):
                authored = copy.deepcopy(self.episode); authored['options'][flag] = value
                report = copy.deepcopy(authored)
                self.assertTrue(review.report_script_matches(report, authored))
                report['options'][flag] = not value
                self.assertFalse(review.report_script_matches(report, authored))
                report['options'].pop(flag)
                self.assertFalse(review.report_script_matches(report, authored))

    def test_content_voice_model_and_other_options_are_not_normalized(self):
        mutations = [lambda x: x['options'].update(best_of=1), lambda x: x['options'].update(seed=4201),
                     lambda x: x['options'].update(temperature=True), lambda x: x.update(model='different'),
                     lambda x: x['options'].update(other_default=True),
                     lambda x: x['speakers']['host'].update(voice='reference_s2'),
                     lambda x: x['turns'][0].update(text='Neunundneunzig, sondern neunundsiebzig.')]
        for change in mutations:
            report = copy.deepcopy(self.episode); change(report)
            self.assertFalse(review.report_script_matches(report, self.episode))

    def test_preexisting_null_normalization_is_retained(self):
        report = copy.deepcopy(self.episode); report['optional'] = None
        self.assertTrue(review.report_script_matches(report, self.episode))
        self.assertFalse(review.report_script_matches(None, self.episode))


if __name__ == '__main__': unittest.main()
