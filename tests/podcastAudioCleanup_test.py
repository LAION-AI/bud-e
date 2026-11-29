"""Local synthetic evidence: no model downloads, network, or public writes."""
import importlib.util
from pathlib import Path
import sys
import unittest
import json
import tempfile
import wave
import hashlib
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import podcast_audio_cleanup as cleanup
spec = importlib.util.spec_from_file_location('cleanup_cli', Path(__file__).resolve().parents[1] / 'scripts/cleanup-learning-podcasts.py')
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


def words(text, step=.3):
    return [{'word': w, 'start': i * step, 'end': (i + 1) * step - .03}
            for i, w in enumerate(text.split())]


class CleanupTests(unittest.TestCase):
    def test_editorially_quarantined_boolean_result_is_rejected(self):
        path = Path('/mnt/md3/spirit/bude-podcast-production/fleet-de-20261115/batches/retake-code-repeat-01/private-reviews/scoped-492-g5l2q8au/scoped-492-assembly.results.json')
        with self.assertRaisesRegex(ValueError, 'quarantined'):
            cli.adopt_fleet_result(Path('/tmp/not-used'), path, [492])

    def test_bias_quarantine_is_bound_to_review_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            work = root / 'work'
            work.mkdir()
            cli.save(work / 'inventory.json', {'entries': [{}] * 794})
            review = root / 'renamed-review.json'
            cli.save(review, {'results': [{'originalInventoryIndex': 793, 'scopedEditorialDecision': {
                'originalReviewSha256': '3909e23381422a98d6caed24da4d84b0da296c2b0d16ffd3a019c97bab6dd3e5'}}]})
            with patch.object(cli, 'ROOTS', [root, root]):
                with self.assertRaisesRegex(ValueError, 'quarantined'):
                    cli.adopt_fleet_result(work, review, [793])

    text = 'Bitte bewahre die letzte vollständige richtige Antwort.'

    def test_boundary_silence_preserves_authored_thinking_pause(self):
        entry, other = {'turn': 0}, {'turn': 1}
        first = {'keepRanges': [[0, 3]], 'quietIntervals': [[2.75, 3.1]]}
        second = {'keepRanges': [[0, 2]], 'quietIntervals': [[0, .4]]}
        episode = {'turns': [{'type': 'speech'}, {'type': 'speech'}]}
        self.assertAlmostEqual(cli.bounded_silent_gap(episode, entry, first, other, second, .4), .2)
        episode = {'turns': [{'type': 'speech'}, {'type': 'pause'}, {'type': 'speech'}]}
        other['turn'] = 2
        self.assertEqual(cli.bounded_silent_gap(episode, entry, first, other, second, 2), 2)

    def test_one_scoped_dice_representation_never_waives_changed_numbers(self):
        entry = {'index': 531, 'identity': '787b7853f913bd57af3b4c40b5defc5f4ea94687af4c5272aad8aababc2b412a',
                 'text': 'Zähle für deinen Vergleich die Sechsen und teile durch die Anzahl aller Würfe. Notiere die Anteile für zehn, hundert und tausend Versuche. So vergleichst du fair trotz unterschiedlicher Gesamtzahlen.'}
        edit = {'audioSha256': '314bdb0a681b9bf240280047b1636473df06b2b3c9b74fe49341f244162bbb69',
                'provenance': '3aca8fff9cad10b339b8ae2db07b7e73617e47eee5015df7a691a3aab947c6da',
                'primaryASR': 'Zähle für deinen Vergleich die Sechsen und teile durch die Anzahl aller Würfe. Notiere die Anteile für 10, 100 und 1000 Versuche. So vergleichst du fair trotz unterschiedlicher Gesamtzahlen.',
                'secondaryASR': 'Zähle für deinen Vergleich die 6 und teile durch die Anzahl aller Würfe. Notiere die Anteile für 10, 100 und 1000 Versuche. So vergleichst du fair trotz unterschiedlicher Gesamtzahlen.',
                'reviewReasons': ['Second ASR differs in number/negation/polarity: inspect or retake'], 'edits': []}
        with patch.object(cli, 'verification', return_value=None):
            self.assertEqual(cli.unresolved(Path('/unused'), entry, edit), [])
            edit['secondaryASR'] = edit['secondaryASR'].replace('1000', '100')
            self.assertEqual(len(cli.unresolved(Path('/unused'), entry, edit)), 1)

    def test_decimal_review_resolution_is_index_and_proof_scoped(self):
        edit = {'reviewReasons': ['Second ASR differs in number/negation/polarity: inspect or retake'], 'edits': []}
        proof = {'passed': True, 'scopedEditorialVariant': {'reason': 'exact decimal'}}
        with patch.object(cli, 'verification', return_value=proof):
            self.assertEqual(cli.unresolved(Path('/unused'), {'index': 450}, edit), [])
            self.assertEqual(len(cli.unresolved(Path('/unused'), {'index': 451}, edit)), 1)
        with patch.object(cli, 'verification', return_value={'passed': False}):
            self.assertEqual(len(cli.unresolved(Path('/unused'), {'index': 450}, edit)), 1)

    def test_published_revision_chain_checks_all_audio_hashes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            public = root / 'public'
            public.mkdir()
            values = [{'src': '/learning-audio/a.mp3'}, {'src': '/learning-audio/b.mp3'},
                      {'src': '/learning-audio/c.mp3'}]
            for value in values:
                (public / Path(value['src']).name).write_bytes(value['src'].encode())
            rows = []
            for before, after in zip(values, values[1:]):
                rows.append({'lesson': 'lesson', 'before': before, 'after': after,
                             'originalSha256': cli.digest(public / Path(before['src']).name),
                             'sha256': cli.digest(public / Path(after['src']).name)})
            cli.save(root / 'staged-release.json', {'staged': rows})
            lesson = {'id': 'lesson', 'currentPodcast': values[0]}
            self.assertTrue(cli.published_revision_chain(root, lesson, values[-1], public))
            (public / 'b.mp3').write_bytes(b'tampered')
            self.assertFalse(cli.published_revision_chain(root, lesson, values[-1], public))

    def test_fleet_adoption_rejects_failed_and_wrong_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            work = root / 'work'
            work.mkdir()
            entry = {'index': 0, 'identity': 'original', 'lesson': 'lesson', 'text': self.text}
            cli.save(work / 'inventory.json', {'entries': [entry]})
            audio = root / 'audio.wav'
            audio.write_bytes(b'audio')
            result = {'originalInventoryIndex': 0, 'originalIdentity': 'original', 'originalLesson': 'lesson',
                      'originalText': self.text, 'exactText': self.text, 'path': str(audio),
                      'sha256': cli.digest(audio), 'passed': False, 'reasons': []}
            review = root / 'results.json'
            cli.save(review, {'results': [result]})
            with patch.object(cli, 'ROOTS', [root, root]):
                with self.assertRaises(ValueError):
                    cli.adopt_fleet_result(work, review, [0])
                result.update(passed=True, originalIdentity='different')
                cli.save(review, {'results': [result]})
                with self.assertRaises(ValueError):
                    cli.adopt_fleet_result(work, review, [0])
            self.assertEqual(cli.read(work / 'inventory.json')['entries'], [entry])

    def test_fleet_adoption_binds_review_and_preserves_original(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            work = root / 'work'
            work.mkdir()
            entry = {'index': 0, 'identity': 'original', 'lesson': 'lesson', 'text': self.text}
            cli.save(work / 'inventory.json', {'entries': [entry]})
            audio = root / 'audio.wav'
            audio.write_bytes(b'audio')
            result = {'originalInventoryIndex': 0, 'originalIdentity': 'original', 'originalLesson': 'lesson',
                      'originalText': self.text, 'exactText': self.text, 'path': str(audio),
                      'sha256': cli.digest(audio), 'passed': True, 'reasons': [], 'duration': 1,
                      'words': words(self.text), 'asrProof': {'parakeetRevision': cli.asr_revision(),
                          'parakeetWindows': [{'text': self.text}]}}
            review = root / 'results.json'
            cli.save(review, {'results': [result]})
            with patch.object(cli, 'ROOTS', [root, root]), patch.object(cli, 'audit_entry', side_effect=RuntimeError('audit failed')):
                with self.assertRaises(RuntimeError):
                    cli.adopt_fleet_result(work, review, [0])
                self.assertEqual(cli.read(work / 'inventory.json')['entries'], [entry])
            with patch.object(cli, 'ROOTS', [root, root]), patch.object(cli, 'audit_entry'):
                cli.adopt_fleet_result(work, review, [0])
                adopted = cli.read(work / 'inventory.json')['entries'][0]
                self.assertEqual(cli.read(work / 'retake-originals/00000.json'), entry)
                cli.verify_source(adopted)
                raw = root / 'raw-recognitions.json'
                raw.write_text('raw evidence')
                result['scopedEditorialDecision'] = {'rawRecognitionsSha256': cli.digest(raw), 'audioSha256': result['sha256']}
                cli.save(review, {'results': [result]})
                adopted['adoptedRetake']['reviewSha256'] = cli.digest(review)
                cli.verify_source(adopted)
                raw.write_text('changed evidence')
                with self.assertRaises(RuntimeError):
                    cli.verify_source(adopted)

    def test_replacing_adoption_is_explicit_and_keeps_history(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            work = root / 'work'
            work.mkdir()
            original = {'index': 0, 'identity': 'original', 'lesson': 'lesson', 'text': self.text}
            first_audio = root / 'first.wav'
            first_audio.write_bytes(b'first')
            previous = {**original, 'source': str(first_audio), 'adoptedRetake': {'sha256': cli.digest(first_audio)}}
            cli.save(work / 'inventory.json', {'entries': [previous]})
            cli.save(work / 'retake-originals/00000.json', original)
            audio = root / 'second.wav'
            audio.write_bytes(b'second')
            result = {'originalInventoryIndex': 0, 'originalIdentity': 'original', 'originalLesson': 'lesson',
                      'originalText': self.text, 'exactText': self.text, 'path': str(audio),
                      'sha256': cli.digest(audio), 'passed': True, 'reasons': [], 'duration': 1,
                      'words': words(self.text), 'asrProof': {'parakeetRevision': cli.asr_revision(),
                          'parakeetWindows': [{'text': self.text}]}}
            review = root / 'results.json'
            cli.save(review, {'results': [result]})
            with patch.object(cli, 'ROOTS', [root, root]), patch.object(cli, 'audit_entry'):
                with self.assertRaises(ValueError):
                    cli.adopt_fleet_result(work, review, [0])
                cli.adopt_fleet_result(work, review, [0], allow_replacement=True)
                adopted = cli.read(work / 'inventory.json')['entries'][0]
                history = adopted['previousRetakeEvidence']
                self.assertEqual(cli.read(Path(history['path'])), previous)
                self.assertEqual(cli.digest(Path(history['path'])), history['sha256'])
                self.assertEqual(cli.read(work / 'retake-originals/00000.json'), original)
                cli.verify_source(adopted)
                Path(history['path']).write_text('tampered')
                with self.assertRaises(RuntimeError):
                    cli.verify_source(adopted)
                cli.save(Path(history['path']), previous)
                result['passed'] = False
                cli.save(review, {'results': [result]})
                with self.assertRaises(RuntimeError):
                    cli.verify_source(adopted)

    def test_space_tokens_and_delayed_punctuation(self):
        got = cleanup.parakeet_words({'windows': [{'tokens': [' Bitte', ' be', 'wahre', '.', ' ', ' ja'],
                                                  'timestamps': [0, .3, .5, 1.7, 1.8, 2]}]})
        self.assertEqual([w['word'] for w in got], ['Bitte', 'bewahre.', 'ja'])
        self.assertEqual(got[1]['lastTokenStart'], .5)

    def test_first_complete_rendition_not_repeated_ending(self):
        original = words(self.text + ' ' + self.text)
        self.assertEqual(cleanup.final_anchor(self.text, original)['index'], len(self.text.split()) - 1)

    def test_cut_in_actual_quiet_even_if_token_emitted_late(self):
        primary = words(self.text)
        last_end = primary[-1]['end']
        secondary = [dict(w, lastTokenStart=w['end'] + .03) for w in primary]
        cut = cleanup.safe_final_cut(self.text, primary, secondary, [[last_end + .02, last_end + .9]], 10)
        self.assertIsNotNone(cut)
        self.assertGreaterEqual(cut - .1, last_end + .02)

    def test_never_cut_just_because_asr_has_ended(self):
        primary = words(self.text)
        self.assertIsNone(cleanup.safe_final_cut(self.text, primary, primary, [], 10))

    def test_both_recognizers_must_find_last_phrase(self):
        primary = words(self.text)
        self.assertIsNone(cleanup.safe_final_cut(self.text, primary, words('Das Ende fehlt'), [[2, 6]], 10))

    def test_numbers_and_negation_are_not_fuzzy_matched(self):
        self.assertIsNone(cleanup.final_anchor('Es sind nicht fünfzehn Ampere.', words('Es sind fünfzig Ampere.')))

    def test_split_numeric_fragments_keep_actual_value(self):
        expected = 'Es ergibt bei vierundzwanzig Grad insgesamt drei Komma eins.'
        got = words('Es ergibt bei 24 Grad insgesamt 3 ,1.')
        self.assertEqual(cleanup.final_anchor(expected, got)['index'], len(got) - 1)

    def test_boundary_spelling_tolerance_does_not_approve_script(self):
        text = 'Wir müssen die zufälligen Begleitmerkmale trennen.'
        got = words('Wir müssen die zufälligen Begleitmärkmalen trennen.')
        anchor = cleanup.final_anchor(text, got)
        self.assertIsNotNone(anchor)
        self.assertIn('boundaryOnlySpellingTolerance', anchor)

    def test_silence_detection_uses_audio_not_missing_words(self):
        import numpy as np
        samples = np.concatenate([np.ones(3200, dtype='float32') * .1,
                                  np.zeros(24000, dtype='float32'),
                                  np.ones(3200, dtype='float32') * .1])
        quiet = cleanup.quiet_intervals(samples)
        self.assertEqual(len(quiet), 1)
        self.assertAlmostEqual(quiet[0][0], .2)
        self.assertAlmostEqual(quiet[0][1], 1.7)

    def test_dates_and_spelling_but_not_different_values(self):
        self.assertEqual(cleanup.compact('neunzehnhundertfünfundvierzig'), cleanup.compact('1945'))
        self.assertEqual(cleanup.compact('siebziger Jahren'), cleanup.compact('70er Jahren'))
        self.assertNotEqual(cleanup.compact('1975'), cleanup.compact('19575'))
        self.assertEqual(cleanup.compact('Fotosynthese'), cleanup.compact('Photosynthese'))

    def test_previous_cut_can_only_extend_into_known_quiet(self):
        result = cleanup.plan(self.text, words(self.text), None, [[2.1, 3]], 4, 2.14)
        self.assertEqual(result['edits'][0]['kind'], 'extend-old-cut-with-verified-silence')
        self.assertAlmostEqual(result['keepRanges'][-1][1], 2.26)
        self.assertEqual(result['fades'][-1]['out'], .1)

    def test_trim_long_quiet_keep_short_and_voiced_content(self):
        ranges, edits, empty = cleanup.keep_ranges(10, [[0, 2], [3, 3.8], [4, 6], [8, 10]])
        self.assertFalse(empty)
        self.assertEqual(len(edits), 3)
        self.assertTrue(any(a < 3 and b > 3.8 for a, b in ranges))
        self.assertAlmostEqual(ranges[0][0], 1.84)
        self.assertAlmostEqual(ranges[-1][1], 8.2)

    def test_completely_silent_contribution_needs_retake_not_deletion(self):
        ranges, _, empty = cleanup.keep_ranges(10, [[0, 10]])
        self.assertTrue(empty)
        self.assertEqual(ranges, [[0, 10]])

    def test_planned_thinking_pause_stays(self):
        episode = {'turns': [{'type': 'speech'}, {'type': 'pause', 'duration_ms': 2000}, {'type': 'speech'}]}
        self.assertEqual(cleanup.speech_gap(episode, 0, 2, 2.4), 2)
        self.assertEqual(cleanup.speech_gap(episode, 0, 1, 4), .4)
        self.assertEqual(cli.episode_gap(episode, 0, 2, 2.4), 2.4)
        self.assertEqual(cli.episode_gap(episode, 0, 2, 2.17), 2.17)

    def test_fades_only_in_measured_quiet(self):
        fades, errors = cleanup.fade_windows([[0, 3]], [[2.8, 4]], 5)
        self.assertEqual(fades[0]['out'], .1)
        self.assertFalse(errors)
        fades, errors = cleanup.fade_windows([[0, 3]], [], 5)
        self.assertEqual(fades[0]['out'], 0)
        self.assertTrue(errors)

    def test_metadata_patch_preserves_comma_and_other_lesson_fields(self):
        old = {'src': '/learning-audio/original.mp3', 'language': 'de'}
        new = {**old, 'src': '/learning-audio/version-q123.mp3'}
        source = json.dumps({'key': 'unchanged', 'podcast': old, 'screens': ['Keep me']}, indent=2)
        before, after = cli.metadata_blocks(old, new, source)
        self.assertTrue(before.endswith(','))
        changed = json.loads(source.replace(before, after))
        self.assertEqual(changed, {'key': 'unchanged', 'podcast': new, 'screens': ['Keep me']})

    def test_real_ffmpeg_cut_preserves_tones_and_compresses_silence(self):
        import numpy as np
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, target = root / 'source.wav', root / 'edited.wav'
            rate = 48000
            tone = (.12 * np.sin(2 * np.pi * 440 * np.arange(rate) / rate)).astype('float32')
            samples = np.concatenate([tone, np.zeros(rate * 2), tone])
            with wave.open(str(source), 'wb') as wav:
                wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(rate)
                wav.writeframes((samples * 32767).astype('<i2').tobytes())
            ranges, _, empty = cleanup.keep_ranges(4, [[1, 3]])
            fades, errors = cleanup.fade_windows(ranges, [[1, 3]], 4)
            self.assertFalse(empty or errors)
            edit = {'keepRanges': ranges, 'fades': fades}
            cli.render_clip({'source': str(source), 'sourceOffset': 0, 'duration': 4}, edit, target)
            with wave.open(str(target), 'rb') as wav:
                output = np.frombuffer(wav.readframes(wav.getnframes()), dtype='<i2').astype('float32') / 32768
                self.assertEqual(wav.getframerate(), rate)
                self.assertAlmostEqual(len(output) / rate, 2.32, places=3)
            self.assertGreater(float(np.max(np.abs(output[:rate]))), .1)
            self.assertGreater(float(np.max(np.abs(output[-rate:]))), .1)

    def test_changed_original_is_rejected_even_if_old_asr_cache_exists(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            audio = root / 'original.mp3'
            audio.write_bytes(b'Original fixture')
            turn = {'turn': 0, 'text': 'Exact script'}
            (root / 'report.json').write_text(json.dumps({'timeline': [turn]}))
            identity = hashlib.sha256((cli.digest(audio) + json.dumps(turn, sort_keys=True)).encode()).hexdigest()
            entry = {'source': str(audio), 'identity': identity, 'turn': 0, 'sourceRow': {}}
            with patch.object(cli, 'ROOTS', [root]):
                cli.verify_source(entry)
                audio.write_bytes(b'Changed fixture')
                with self.assertRaisesRegex(RuntimeError, 'changed'):
                    cli.verify_source(entry)

    def test_unpublished_episode_is_never_staged_automatically(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cli.save(root / 'inventory.json', {'lessons': [{'wasPublished': False, 'key': 'pending'}], 'entries': []})
            with redirect_stdout(StringIO()):
                cli.stage(root)
            release = cli.read(root / 'staged-release.json')
            self.assertEqual(release['staged'], [])
            self.assertFalse(release['lessonMetadataApplied'])


if __name__ == '__main__':
    unittest.main()
