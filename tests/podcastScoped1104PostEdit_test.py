"""Synthetic guard tests for the pinned 1104 post-edit exception."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
spec = importlib.util.spec_from_file_location('scoped1104_cleanup', Path(__file__).resolve().parents[1] / 'scripts/cleanup-learning-podcasts.py')
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)

IDENTITY = '87937aa0fe966f24132c7703fda2f2d6354d7533f20da78c11b6a826721fa496'
AUDIO_SHA = '1425a972340e41db19594be7dd0a1ed5e1286eacab46a747433caa01210dcb2e'
RAW_SHA = '61e2cd51717bcb55e63a72edf29ed69107b887d87ea5a0ebd512f13644d5a525'
TRANSCRIPT = ('Die Empfangsfortsätze haben einen Fachnamen aus neun Buchstaben. Er beginnt mit den Anfangsbuchstaben von Dora, Emil und Nordpol. '
              'Dann folgen die Anfangsbuchstaben von Dora, Richard, Ida, Theodor, Emil und Nordpol. Über diese Fortsätze empfängt die Zelle unter anderem Signale. '
              'Über das Axon kann sie Signale weitergeben. Die biologischen Vorgänge sind viel komplexer als die Rechnungen unseres Lebens. '
              'Die Rechnung unseres Lernmodells.')


class Scoped1104PostEditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.work = self.root / 'work'; (self.work / 'verification').mkdir(parents=True)
        self.audio = self.root / 'audio.wav'; self.audio.write_bytes(b'synthetic-pinned-audio')
        self.raw = self.root / 'raw-proof.json'; self.raw.write_bytes(b'synthetic-pinned-raw')
        self.review = self.root / 'review.json'
        self.text = 'Synthetischer unveränderter Reviewtext.'
        self.row = {'originalInventoryIndex': 1104, 'originalIdentity': 'case-id', 'passed': True,
                    'sha256': AUDIO_SHA, 'exactText': self.text, 'editorialRevision': None,
                    'scopedEditorialDecision': {'audioSha256': AUDIO_SHA, 'rawProofSha256': RAW_SHA}}
        self.review.write_text(json.dumps({'results': [self.row]}))
        self.entry = {'index': 1104, 'identity': 'case-id', 'source': str(self.audio), 'text': self.text,
                      'adoptedRetake': {'sha256': AUDIO_SHA, 'reviewPath': str(self.review),
                                        'reviewSha256': cli.digest(self.review), 'editorialRevision': None}}
        self.proof = {'identity': IDENTITY, 'audio': str(self.audio), 'sha256': AUDIO_SHA, 'passed': False,
                      'transcript': TRANSCRIPT, 'extraWords': [], 'longQuietIntervals': [],
                      'match': {'match': {'protectedDifference': False}}}
        self.path = self.work / 'verification/01104.json'
        self.original_digest = cli.digest; cli.SOURCE_HASHES.clear()

    def tearDown(self): cli.SOURCE_HASHES.clear(); self.tmp.cleanup()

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
        result = self.run_case(); self.assertTrue(result['passed'])
        self.assertFalse(result['scopedEditorialVariant']['humanListeningReview'])

    def test_wrong_identity_audio_or_review_fails(self):
        self.assertIsNone(self.run_case(expected_identity='other'))
        self.proof['sha256'] = '0' * 64; self.assertIsNone(self.run_case())
        self.proof['sha256'] = AUDIO_SHA; self.entry['adoptedRetake']['reviewSha256'] = '0' * 64
        with self.assertRaisesRegex(RuntimeError, 'review evidence changed'): self.run_case()

    def test_plan_or_entry_change_changes_real_verification_identity(self):
        original = cli.verification_identity(self.entry, {'keepRanges': [[0, 1]]})
        self.assertNotEqual(original, cli.verification_identity(self.entry, {'keepRanges': [[0, 1.1]]}))
        changed = {**self.entry, 'text': self.text + ' Zusatz'}
        self.assertNotEqual(original, cli.verification_identity(changed, {'keepRanges': [[0, 1]]}))

    def test_tail_quiet_and_polarity_flag_fail(self):
        self.proof['extraWords'] = ['Zusatz']; self.assertFalse(self.run_case()['passed'])
        self.proof['extraWords'] = []; self.proof['longQuietIntervals'] = [[1, 3]]; self.assertFalse(self.run_case()['passed'])
        self.proof['longQuietIntervals'] = []; self.proof['match']['match']['protectedDifference'] = True
        self.assertFalse(self.run_case()['passed'])

    def test_changed_transcript_with_stale_flags_fails(self):
        for old, new in [('kann sie', 'kann sie nicht'), ('neun Buchstaben', 'acht Buchstaben'),
                         ('unseres Lernmodells.', 'unseres Lernmodells. Zusatz')]:
            self.proof['transcript'] = TRANSCRIPT.replace(old, new)
            with self.subTest(change=old): self.assertFalse(self.run_case()['passed'])

    def test_bad_raw_proof_and_different_review_audio_fail(self):
        self.assertFalse(self.run_case(raw_valid=False)['passed'])
        self.row['scopedEditorialDecision']['audioSha256'] = '0' * 64
        self.review.write_text(json.dumps({'results': [self.row]})); self.entry['adoptedRetake']['reviewSha256'] = cli.digest(self.review)
        self.assertFalse(self.run_case()['passed'])


if __name__ == '__main__': unittest.main()
