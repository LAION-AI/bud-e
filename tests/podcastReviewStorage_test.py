import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'; sys.path.insert(0, str(SCRIPTS))
import podcast_lesson_cache as cache
import podcast_review_storage as storage
spec = importlib.util.spec_from_file_location('review_storage_runner_test', SCRIPTS / 'run-podcast-review.py')
runner = importlib.util.module_from_spec(spec); spec.loader.exec_module(runner)


class ReviewStorageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.path = self.root / 'results.json'

    def tearDown(self): self.tmp.cleanup()

    def test_real_retakes_quiet_intervals_and_gaps_roundtrip_without_rewrite(self):
        summary = {'diagnosticPassed': False, 'wholeQuietIntervals': [(0., .12), (3.4, 3.6)],
                   'timelineGaps': [(0., .12)], 'turnProofs': [{'turn': 0, 'diagnosticPassed': False}]}
        cache.immutable(self.path, summary); before = self.path.read_bytes(); info = self.path.stat()
        with self.assertRaisesRegex(ValueError, 'Cached evidence changed'): cache.immutable(self.path, summary)
        storage.immutable(self.path, summary)
        self.assertEqual(self.path.read_bytes(), before); self.assertEqual(self.path.stat().st_mtime_ns, info.st_mtime_ns)

    def test_changed_number_text_pass_flag_and_json_types_are_rejected(self):
        value = {'time': 1.0, 'text': 'nicht drei', 'passed': False}
        storage.immutable(self.path, value); before = self.path.read_bytes()
        for key, replacement in [('time', 2.), ('text', 'drei'), ('passed', True), ('passed', 0), ('time', 1)]:
            with self.subTest(key=key, replacement=replacement), self.assertRaises(storage.CacheEvidenceConflict):
                storage.immutable(self.path, {**value, key: replacement})
            self.assertEqual(self.path.read_bytes(), before)

    def test_new_files_private_and_idempotent(self):
        storage.immutable(self.path, {'gaps': [(0., .2)]})
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        storage.immutable(self.path, {'gaps': [[0., .2]]})
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_symlink_duplicate_keys_and_nonfinite_values_rejected(self):
        target = self.root/'target'; target.write_text('{}'); self.path.symlink_to(target)
        with self.assertRaises(storage.CacheEvidenceConflict): storage.immutable(self.path, {})
        self.path.unlink()
        self.path.write_text('{"passed":true,"passed":false}')
        with self.assertRaises(storage.CacheEvidenceConflict): storage.immutable(self.path, {'passed':False})
        self.path.write_text('{"passed":')
        with self.assertRaisesRegex(storage.CacheEvidenceConflict, 'unreadable'): storage.immutable(self.path, {'passed':False})
        self.path.unlink()
        for value in (float('nan'), float('inf')):
            with self.assertRaises(ValueError): storage.immutable(self.path, {'time':value})
        self.assertFalse(self.path.exists())

    def test_wrapper_keeps_recognition_fingerprint_and_old_writer_unchanged(self):
        source = self.root/'input'; source.write_bytes(b'unchanged')
        key = cache.fingerprint([source]); old_writer = cache.immutable; old_argv = sys.argv
        def review(): cache.immutable(self.path, {'quiet':[(0., .1)], 'passed':False})
        with patch.object(runner, 'load_reviewer', return_value=SimpleNamespace(main=review)), contextlib.redirect_stdout(io.StringIO()):
            runner.run('retake', ['--resume']); before = self.path.read_bytes()
            runner.run('retake', ['--resume'])
        self.assertEqual(before, self.path.read_bytes()); self.assertEqual(key, cache.fingerprint([source]))
        self.assertIs(cache.immutable, old_writer); self.assertIs(sys.argv, old_argv)

    def test_wrapper_restores_writer_after_failure(self):
        old = cache.immutable
        def bad(): raise RuntimeError('real validation failure')
        with patch.object(runner, 'load_reviewer', return_value=SimpleNamespace(main=bad)), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, 'real validation'): runner.run('original', [])
        self.assertIs(cache.immutable, old)


if __name__ == '__main__': unittest.main()
