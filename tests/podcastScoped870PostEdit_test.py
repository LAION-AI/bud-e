"""Synthetic guard tests for the narrowly pinned 870 post-edit exception."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
spec = importlib.util.spec_from_file_location('scoped870_cleanup', Path(__file__).resolve().parents[1] / 'scripts/cleanup-learning-podcasts.py')
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)

IDENTITY = '7b73a29602d4362010b3f6ad24f49bc5d03b50dc7add71ecc019ba719ab80a71'
AUDIO_SHA = 'd1997c63bcf785abd5990f7d083af50563e87eec459af00bc5604978c060bdb3'
RAW_SHA = '3486ed4013cc0a4219be4bde153d0ea6c5d0f569de73466bf7722cc25db2065f'
TRANSCRIPT = ('Diese Idee heißt Polymorphie, also Vielgestaltigkeit. Die Schnittstelle bleibt gleich, während die Ausführung unterschiedlich sein kann. '
              'Der Methodenname beginnt mit den Anfangsbuchstaben von Gustav, Ida und Berta. Alle Buchstaben schreibt man klein, '
              'danach folgen ein Unterstrich und das Wort laut. Der Hund kann bellen, die Katze gibt ihren typischen Ruf von sich. '
              'Der Aufrufer muss nicht alle Einzelheiten kennen. Einzelheiten kennen.')


class Scoped870PostEditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.work = self.root / 'work'; (self.work / 'verification').mkdir(parents=True)
        self.audio = self.root / 'audio.wav'; self.audio.write_bytes(b'synthetic-pinned-audio')
        self.raw = self.root / 'raw-proof.json'; self.raw.write_bytes(b'synthetic-pinned-raw')
        self.review = self.root / 'review.json'
        self.text = 'Der Aufrufer muss nicht alle Einzelheiten kennen.'
        self.row = {'originalInventoryIndex': 870, 'originalIdentity': 'case-id', 'passed': True,
                    'sha256': AUDIO_SHA, 'exactText': self.text, 'editorialRevision': None,
                    'scopedEditorialDecision': {'audioSha256': AUDIO_SHA, 'rawProofSha256': RAW_SHA}}
        self.review.write_text(json.dumps({'results': [self.row]}))
        self.entry = {'index': 870, 'identity': 'case-id', 'source': str(self.audio), 'text': self.text,
                      'adoptedRetake': {'sha256': AUDIO_SHA, 'reviewPath': str(self.review),
                                        'reviewSha256': cli.digest(self.review), 'editorialRevision': None}}
        self.proof = {'identity': IDENTITY, 'audio': str(self.audio), 'sha256': AUDIO_SHA, 'passed': False,
                      'transcript': TRANSCRIPT,
                      'extraWords': ['Einzelheiten', 'kennen.'], 'longQuietIntervals': [],
                      'match': {'joinedEqual': True, 'complete': True, 'match': {'protectedDifference': False}}}
        self.path = self.work / 'verification/00870.json'
        self.original_digest = cli.digest
        cli.SOURCE_HASHES.clear()

    def tearDown(self):
        cli.SOURCE_HASHES.clear(); self.tmp.cleanup()

    def run_case(self, raw_valid=True, expected_identity=IDENTITY):
        self.path.write_text(json.dumps(self.proof))
        def digest(path):
            p = Path(path)
            if p == self.audio: return AUDIO_SHA
            if p == self.raw: return RAW_SHA if raw_valid else '0' * 64
            return self.original_digest(p)
        with patch.object(cli, 'ROOTS', [self.root, self.root]), patch.object(cli, 'digest', side_effect=digest), \
             patch.object(cli, 'verification_identity', return_value=expected_identity):
            return cli.verification(self.work, self.entry, {})

    def test_only_referenced_proof_passes(self):
        result = self.run_case()
        self.assertTrue(result['passed'])
        self.assertFalse(result['scopedEditorialVariant']['humanListeningReview'])

    def test_changed_post_edit_identity_or_audio_fails(self):
        self.assertIsNone(self.run_case(expected_identity='other'))
        self.proof['sha256'] = '0' * 64
        self.assertIsNone(self.run_case())

    def test_other_tail_negation_or_quiet_fails(self):
        for key, value in [('extraWords', ['kennen.']), ('extraWords', ['Einzelheiten', 'kennen.', 'extra']),
                           ('longQuietIntervals', [[2, 4]])]:
            original = self.proof[key]; self.proof[key] = value
            with self.subTest(key=key, value=value): self.assertFalse(self.run_case()['passed'])
            self.proof[key] = original
        self.proof['match']['match']['protectedDifference'] = True
        self.assertFalse(self.run_case()['passed'])
        self.proof['match']['match']['protectedDifference'] = False
        self.proof['match']['joinedEqual'] = False
        self.assertFalse(self.run_case()['passed'])

    def test_wrong_raw_proof_sha_and_review_audio_fail(self):
        self.assertFalse(self.run_case(raw_valid=False)['passed'])
        self.row['scopedEditorialDecision']['audioSha256'] = '0' * 64
        self.review.write_text(json.dumps({'results': [self.row]}))
        self.entry['adoptedRetake']['reviewSha256'] = cli.digest(self.review)
        self.assertFalse(self.run_case()['passed'])

    def test_changed_review_hash_rejected(self):
        self.entry['adoptedRetake']['reviewSha256'] = '0' * 64
        with self.assertRaisesRegex(RuntimeError, 'review evidence changed'): self.run_case()

    def test_changed_transcript_negation_cannot_reuse_stale_match_flags(self):
        self.proof['transcript'] = self.proof['transcript'].replace('muss nicht', 'muss')
        self.assertFalse(self.run_case()['passed'])


if __name__ == '__main__': unittest.main()
