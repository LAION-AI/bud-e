import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('source_variant_audit_test', SCRIPTS / 'audit-new-lesson-whole-audio.py')
audit = importlib.util.module_from_spec(spec); spec.loader.exec_module(audit)
variants = audit.source_variants
review = audit.fleet.review


def words(text):
    return [{'word': word, 'start': .2 + i * .2, 'end': .3 + i * .2} for i, word in enumerate(text.split())]


class SourceVariantsTest(unittest.TestCase):
    def setUp(self):
        self.text = 'Eine Saite schwingt nicht dreimal'
        self.raw = words('Eine Seite schwingt nicht dreimal')
        self.normalized = words(self.text)
        self.ops = [{'tokenIndex': 1, 'before': 'seite', 'after': 'saite'}]

    def test_only_pinned_token_is_normalized_and_raw_is_preserved(self):
        before = copy.deepcopy(self.raw)
        fixed = variants.normalize_fresh(self.text, self.raw, self.ops, review)
        self.assertEqual(review.recognition_tokens(fixed)[0], review.tokens(self.text)); self.assertEqual(self.raw, before)
        self.assertEqual([(w['start'], w['end']) for w in fixed], [(w['start'], w['end']) for w in self.raw])
        self.assertEqual(variants.differences(self.text, self.raw, self.normalized, review), self.ops)
        self.assertEqual(variants.normalize_fresh(self.text, self.normalized, self.ops, review), self.normalized)

    def test_other_changes_missing_words_tails_and_wrong_positions_fail(self):
        for bad in (self.raw[1:], self.raw + words('nochmal'), words('Eine Seite schwingt nicht viermal'),
                    words('Die Seite schwingt nicht dreimal'), words('Eine Seite schwingt dreimal')):
            with self.assertRaises(ValueError): variants.normalize_fresh(self.text, bad, self.ops, review)
        with self.assertRaises(ValueError):
            variants.normalize_fresh(self.text, self.raw, [{'tokenIndex': 0, 'before': 'seite', 'after': 'saite'}], review)

    def test_protected_number_and_polarity_cannot_be_waived(self):
        for text, raw, normalized in [('Nicht drei', words('Nicht vier'), words('Nicht drei')),
                                      ('Kein Test', words('Ein Test'), words('Kein Test'))]:
            with self.assertRaises(ValueError): variants.differences(text, raw, normalized, review)
        with self.assertRaises(ValueError):
            variants.normalize_fresh('Nicht drei', words('Nicht vier'),
                                     [{'tokenIndex': 1, 'before': 'vier', 'after': 'drei'}], review)

    def test_fresh_whole_audit_requires_exact_source_clip_binding(self):
        episode = {'turns': [{'type': 'speech'}]}
        timeline = [{'turn': 0, 'sourceTurn': 7, 'clipSha256': 'a' * 64,
                     'start_s': .1, 'end_s': 1.3, 'text': self.text}]
        quiet = [[0, .1], [1.3, 1.5]]
        equivalences = {0: {'sourceTurn': 7, 'clipSha256': 'a' * 64, 'text': self.text,
                            'models': {'whisper': self.ops, 'parakeet': self.ops}, 'evidenceSha256': 'b' * 64}}
        with self.assertRaises(ValueError): audit.evaluate(episode, timeline, 1.5, quiet, self.raw, self.raw)
        result = audit.evaluate(episode, timeline, 1.5, quiet, self.raw, self.raw, equivalences)
        self.assertEqual(len(result['sourceBoundAsrEquivalences']), 2)
        for field, value in [('sourceTurn', 8), ('clipSha256', 'c' * 64), ('text', 'different')]:
            bad = copy.deepcopy(equivalences); bad[0][field] = value
            with self.assertRaises(ValueError): audit.evaluate(episode, timeline, 1.5, quiet, self.raw, self.raw, bad)

    def test_decision_proof_generates_only_per_clip_operations(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / 'proof.json'
            path.write_text(json.dumps({'clipSha256': 'a' * 64, 'turn': 0,
                'models': {model: {'rawWords': self.raw, 'normalizedWords': self.normalized} for model in ('whisper', 'parakeet')}}))
            episode = {'turns': [{'type': 'speech'}]}
            checked = {'clips': [{'turn': 0, 'origin': 'original', 'clipSha256': 'a' * 64, 'text': self.text,
                                  'decision': {'decisionProofPath': str(path), 'decisionProofSha256': variants.digest(path)}}]}
            result = variants.from_checked(episode, checked, review)
            self.assertEqual(result[0]['models']['whisper'], self.ops)
            self.assertEqual(result[0]['clipSha256'], 'a' * 64)
            path.write_text('{}')
            with self.assertRaises(ValueError): variants.from_checked(episode, checked, review)


if __name__ == '__main__': unittest.main()
