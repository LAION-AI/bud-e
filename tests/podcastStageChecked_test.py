"""Publishing rejects stale clip plans and unmarked adopted audio."""
import importlib.util
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
spec = importlib.util.spec_from_file_location('checked_stage_test', Path(__file__).resolve().parents[1] / 'scripts/stage-checked-learning-podcasts.py')
stage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage)


class FakeCli:
    @staticmethod
    def digest(path):
        return 'audio-sha'


class CheckedStageTest(unittest.TestCase):
    def test_content_revision_must_be_adopted(self):
        self.assertEqual(stage.missing_content_revisions('wie-gpt-denkt', []), [1134, 1135])
        entries = [{'index': 1134, 'adoptedRetake': {'editorialRevision': {'approved': True}}},
                   {'index': 1135, 'adoptedRetake': {}}]
        self.assertEqual(stage.missing_content_revisions('wie-gpt-denkt', entries), [1135])
        entries[1]['adoptedRetake']['editorialRevision'] = {'approved': True}
        self.assertEqual(stage.missing_content_revisions('wie-gpt-denkt', entries), [])
        self.assertEqual(stage.missing_content_revisions('unrelated-lesson', []), [])

    def test_adoption_requires_current_source_text_hash_and_marker(self):
        entry = {'text': 'Original', 'audio': '/private/audio', 'adoptedRetake': {'sha256': 'audio-sha'}}
        plan = {'text': 'Original', 'audioSha256': 'audio-sha', 'edits': []}
        self.assertFalse(stage.plan_matches(FakeCli, entry, plan))
        plan['edits'] = [{'kind': 'independently-verified-exact-script-retake', 'source': 'audio-sha'}]
        self.assertTrue(stage.plan_matches(FakeCli, entry, plan))
        plan['text'] = 'Different'
        self.assertFalse(stage.plan_matches(FakeCli, entry, plan))
        plan['text'], plan['audioSha256'] = 'Original', 'stale'
        self.assertFalse(stage.plan_matches(FakeCli, entry, plan))


if __name__ == '__main__':
    unittest.main()
