"""Offline fleet-retake safety checks: no models or network."""
import copy
import hashlib
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import json

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
spec = importlib.util.spec_from_file_location('fleet_review_test', ROOT/'scripts/review-fleet-podcasts.py')
fleet = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fleet)


def words(value):
    return [{'word': w, 'start': i*.3, 'end': i*.3+.2} for i, w in enumerate(value.split())]


class FleetRetakeTests(unittest.TestCase):
    def test_boundary_trim_is_only_in_measured_quiet(self):
        ranges, edits = [[0, 7.08]], []
        fleet.shorten_boundary_quiet(ranges, edits, [[6.52, 7.08]])
        self.assertAlmostEqual(ranges[-1][1], 6.72)
        self.assertEqual(edits[0]['kind'], 'shorten-measured-boundary-quiet')
        ranges, edits = [[0, 7.08]], []
        fleet.shorten_boundary_quiet(ranges, edits, [[6.52, 6.8]])
        self.assertEqual(ranges, [[0, 7.08]])
        self.assertFalse(edits)

    def setUp(self):
        self.text = 'Eine Änderung um minus eins ist nicht dasselbe wie zwei.'
        self.episode = {'language': 'de', 'options': {'best_of': 8}, 'turns': [{'type': 'speech', 'text': self.text}]}
        self.report = {'job': {'state': 'completed'}, 'script': copy.deepcopy(self.episode), 'timeline': [{'turn': 0, 'start_s': 0, 'end_s': 4, 'text': self.text}]}
        self.inventory = {'entries': [{'index': 0, 'lesson': 'lesson', 'identity': 'a'*64, 'text': self.text}]}
        self.mapping = [{'kind': 'retake', 'originalInventoryIndex': 0, 'originalIdentity': 'a'*64, 'originalLesson': 'lesson', 'replacementText': self.text, 'firstTurn': 0, 'endTurn': 1}]

    def test_exact_source_valid(self):
        fleet.validate_batch(self.episode, self.mapping, self.report, self.inventory)

    def test_prefix_missing_rejected(self):
        self.assertFalse(fleet.strict_match(self.text, words('Änderung um minus eins ist nicht dasselbe wie zwei.')))

    def test_negation_and_numbers_never_waived(self):
        self.assertFalse(fleet.strict_match(self.text, words('Eine Änderung um minus eins ist dasselbe wie zwei.')))
        self.assertFalse(fleet.strict_match(self.text, words('Eine Änderung um minus zwei ist nicht dasselbe wie zwei.')))
        self.assertTrue(fleet.strict_match(self.text, words(self.text)))

    def test_report_turn_text_mismatch(self):
        self.report['timeline'][0]['text'] = 'Anderer Text.'
        with self.assertRaises(ValueError): fleet.validate_batch(self.episode, self.mapping, self.report, self.inventory)

    def test_wrong_original_identity_and_index(self):
        for key, value in [('originalIdentity', 'b'*64), ('originalInventoryIndex', -1), ('originalInventoryIndex', True), ('originalLesson', 'other')]:
            m = copy.deepcopy(self.mapping); m[0][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError): fleet.validate_batch(self.episode, m, self.report, self.inventory)

    def test_stale_materialization_hash(self):
        with tempfile.TemporaryDirectory() as d:
            audio, report = Path(d)/'audio', Path(d)/'report'
            audio.write_bytes(b'audio'); report.write_bytes(b'report')
            manifest = {'audioSha256': hashlib.sha256(b'audio').hexdigest(), 'reportSha256': hashlib.sha256(b'report').hexdigest()}
            fleet.check_source_hashes(audio, report, manifest)
            audio.write_bytes(b'altered')
            with self.assertRaises(ValueError): fleet.check_source_hashes(audio, report, manifest)

    def test_unmapped_or_duplicate_turns_rejected(self):
        with self.assertRaises(ValueError): fleet.validate_batch(self.episode, self.mapping * 2, self.report, self.inventory)
        m = copy.deepcopy(self.mapping); m[0]['endTurn'] = 2
        with self.assertRaises(ValueError): fleet.validate_batch(self.episode, m, self.report, self.inventory)

    def revised(self):
        episode, report, mapping = copy.deepcopy(self.episode), copy.deepcopy(self.report), copy.deepcopy(self.mapping)
        new_text = 'Eine Änderung um minus eins ist nicht dasselbe wie drei.'
        episode['turns'][0]['text'] = new_text
        report['script'] = copy.deepcopy(episode)
        report['timeline'][0]['text'] = new_text
        mapping[0]['replacementText'] = new_text
        return episode, report, mapping, new_text

    def test_unmarked_revision_rejected(self):
        episode, report, mapping, _ = self.revised()
        with self.assertRaises(ValueError): fleet.validate_batch(episode, mapping, report, self.inventory)

    def test_approved_source_bound_revision(self):
        episode, report, mapping, new_text = self.revised()
        mapping[0]['editorialRevision'] = {'beforeText': self.text, 'afterText': new_text, 'reason': 'Bezeichnung gesprochen verständlicher', 'approved': True}
        fleet.validate_batch(episode, mapping, report, self.inventory)
        for field, value in [('beforeText', 'falsch'), ('afterText', 'falsch'), ('reason', '  '), ('approved', False), ('approved', 1)]:
            changed = copy.deepcopy(mapping); changed[0]['editorialRevision'][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError): fleet.validate_batch(episode, changed, report, self.inventory)

    def test_failed_asr_saves_raw_audit_and_identity(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d); batch = base/'batch'; output = base/'output'
            batch.mkdir(); output.mkdir()
            for name, value in [('episode.json', self.episode), ('mapping.json', self.mapping), ('report.json', self.report)]:
                (batch/name).write_text(json.dumps(value), encoding='utf8')
            (batch/'original.mp3').write_bytes(b'original')
            manifest = {'audioSha256': fleet.digest(batch/'original.mp3'), 'reportSha256': fleet.digest(batch/'report.json')}
            def fake_command(args):
                Path(args[-1]).write_bytes(b'raw audio'); return b''
            raw_words = words('Eine Änderung ist falsch.')
            with patch.object(fleet, 'command', side_effect=fake_command), patch.object(fleet, 'recognize', return_value=(raw_words, raw_words, 4.0, [{'text': 'raw'}])), patch.object(fleet, 'samples', return_value=[]), patch.object(fleet.cleanup, 'quiet_intervals', return_value=[[1.0, 1.3]]):
                result = fleet.process(batch, self.inventory, manifest, None, None, output)
            self.assertFalse(result[0]['passed'])
            record = fleet.read(output/'00000'/'result.json')
            audit = fleet.read(output/'00000'/'turn-0000-audit.json')
            self.assertEqual(record['originalIdentity'], 'a'*64)
            self.assertEqual(record['exactText'], self.text)
            self.assertEqual(record['sourceSha256'], manifest['audioSha256'])
            self.assertEqual(audit['whisperWords'], raw_words)
            self.assertEqual(audit['parakeetWords'], raw_words)
            self.assertEqual(audit['quietIntervals'], [[1.0, 1.3]])


if __name__ == '__main__': unittest.main()
