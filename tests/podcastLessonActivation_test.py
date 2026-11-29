import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'; sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('lesson_activation_test', SCRIPTS / 'activate-verified-lesson.py')
activation = importlib.util.module_from_spec(spec); spec.loader.exec_module(activation)


class ActivationTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(); self.root = Path(self.temporary.name)
        self.repos = (self.root / 'buddy', self.root / 'school')
        self.source = 'learning-paths/test/topic/lesson.json'; self.paths = []
        self.original = b'{\n  "key": "lesson",\n  "title": {"de": "Test", "en": "Test"},\n  "screens": [\n  ]\n}\n'
        for repo in self.repos:
            path = repo / self.source; path.parent.mkdir(parents=True); path.write_bytes(self.original); self.paths.append(path)
        self.audio = b'REAL-BYTES-FIXTURE' * 200; self.transcript = b'Test transcript'
        self.metadata = {'src': '/learning-audio/sha256-' + activation.sha(self.audio) + '.mp3', 'language': 'de',
                         'filename': 'lesson.mp3', 'transcript': '/learning-audio/sha256-' + activation.sha(self.transcript) + '.txt',
                         'durationSeconds': 12.34}

    def tearDown(self): self.temporary.cleanup()

    def test_podcast_only_insertion_preserves_all_frozen_content(self):
        patch_bytes, updated = activation.patch_for(self.paths, self.original, self.metadata)
        self.assertEqual(patch_bytes.count(b'*** Update File:'), 2)
        data = json.loads(updated); self.assertEqual(data.pop('podcast'), self.metadata)
        self.assertEqual(data, json.loads(self.original))
        self.assertNotIn(b'*** Delete File:', patch_bytes)

    def test_actual_apply_patch_driver_resume_and_exact_rollback(self):
        executable = Path('/mnt/md3/spirit/bude-podcast-production/lesson-qa-resume-20261116/tools/apply_patch')
        if not executable.is_file(): self.skipTest('Actual production apply_patch driver not installed in this environment')
        activation.apply_metadata(self.paths, self.original, self.metadata, executable)
        _, updated = activation.patch_for(self.paths, self.original, self.metadata)
        self.assertTrue(all(path.read_bytes() == updated for path in self.paths))
        timestamps = [path.stat().st_mtime_ns for path in self.paths]
        activation.apply_metadata(self.paths, self.original, self.metadata, executable)
        self.assertEqual(timestamps, [path.stat().st_mtime_ns for path in self.paths])
        activation.apply_metadata(self.paths, self.original, self.metadata, executable, reverse=True)
        self.assertTrue(all(path.read_bytes() == self.original for path in self.paths))

    def test_independent_user_changes_are_never_overwritten(self):
        self.paths[1].write_bytes(self.original + b' ')
        with self.assertRaisesRegex(ValueError, 'preserving user'):
            activation.apply_metadata(self.paths, self.original, self.metadata, Path('/unused'))
        self.assertEqual(self.paths[0].read_bytes(), self.original)

    def test_full_http_bytes_and_ranges_on_both_sites_are_required(self):
        seen = []
        def fetch(url, headers=None):
            seen.append((url, headers))
            data = self.audio if url.endswith('.mp3') else self.transcript
            if headers:
                return 206, {'Content-Range': 'bytes 0-1023/' + str(len(data))}, data[:1024], url
            return 200, {'Content-Type': 'audio/mpeg' if url.endswith('.mp3') else 'text/plain'}, data, url
        proof = activation.verify_http(self.metadata, fetch)
        self.assertEqual(len(proof), 4); self.assertEqual(len(seen), 6)
        self.assertEqual({p['site'] for p in proof}, set(activation.SITES))
        def bad(url, headers=None):
            code, values, data, final = fetch(url, headers)
            return code, values, data + b'corrupt', final
        with self.assertRaises(ValueError): activation.verify_http(self.metadata, bad)

    def test_both_actual_catalogues_must_contain_exact_metadata(self):
        def fetch(url, headers=None):
            value = {'subjects': [{'key': 'test', 'modules': [{'key': 'topic', 'paths': [{'key': 'lesson', 'podcast': self.metadata}]}]}],
                     'errors': [], 'warnings': [], 'files': 313}
            return 200, {}, json.dumps(value).encode(), url
        self.assertEqual(len(activation.verify_catalogues('test/topic/lesson', self.metadata, fetch)), 2)
        wrong = copy.deepcopy(self.metadata); wrong['filename'] = 'another.mp3'
        with self.assertRaises(ValueError): activation.verify_catalogues('test/topic/lesson', wrong, fetch)

    def test_flags_alone_or_partial_verification_never_activate(self):
        plan = self.root / 'plan.json'; plan.write_text('{}')
        state = self.root / 'state.json'; state.write_text('{"lastCompletePhase":"pcm-ready","passed":true}')
        with self.assertRaisesRegex(ValueError, 'fully verified flat assets'):
            activation.activate(plan, state, self.root / 'driver.json', self.root)
        self.assertTrue(all(path.read_bytes() == self.original for path in self.paths))

    def test_source_paths_are_confined_to_both_learning_path_roots(self):
        self.assertEqual(activation.source_paths(self.source, self.repos), self.paths)
        with self.assertRaises(ValueError): activation.source_paths('learning-paths/../../outside.json', self.repos)


if __name__ == '__main__': unittest.main()
