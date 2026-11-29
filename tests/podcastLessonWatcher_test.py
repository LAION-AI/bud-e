import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

scripts = Path(__file__).resolve().parents[1]/'scripts'
sys.path.insert(0, str(scripts))
spec = importlib.util.spec_from_file_location('lesson_watcher', scripts/'watch-podcast-lesson-reviews.py')
watch = importlib.util.module_from_spec(spec); spec.loader.exec_module(watch)


class WatcherTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.work = self.root/'work'; self.work.mkdir()
        self.batch = self.root/'batch'; self.batch.mkdir()
        self.workspace = self.root/'workspace'; self.workspace.mkdir()
        self.prep = self.root/'preparation.json'; self.selection = self.root/'selection.json'; self.pins = self.root/'pins.json'
        self.prep.write_text(json.dumps({'batches':[{'batchFolder':str(self.batch), 'reviewArtifact':'/review.json'}]}))
        self.selection.write_text('{}'); self.pins.write_text('{}')
        (self.work/'order.json').write_text(json.dumps({'tasks':[{'id':'lesson1', 'kind':'lesson', 'batchFolder':str(self.batch)}]}))
        self.config = {'fleetWork':str(self.work), 'taskId':'lesson1', 'preparation':str(self.prep), 'selection':str(self.selection), 'pins':str(self.pins)}
        self.binding = {'releaseApproved':False, 'episodeSha256':'e'}
        self.binding_patch = patch.object(watch.binding_tool, 'build', return_value=self.binding); self.binding_patch.start()
        self.segment_patch = patch.object(watch.audit, 'check_segment', return_value=None); self.segment_patch.start()

    def tearDown(self): self.binding_patch.stop(); self.segment_patch.stop(); self.temp.cleanup()
    def tick(self, runner): return watch.tick(self.config, self.workspace, 'confighash', runner)

    def test_resume_all_stages_and_remains_held(self):
        def runner(command):
            if command[1].endswith('review-new-lesson-fleet.py'):
                path = self.batch/'private-lesson-reviews'/'new'; path.mkdir(parents=True)
                (path/'results.json').write_text('{}')
                return {'output':str(path), 'passed':False, 'segmentAsrPassed':True}
            if command[1].endswith('audit-new-lesson-whole-audio.py'):
                path = self.batch/'private-whole-audio-audits'/'new'; path.mkdir(parents=True)
                state = watch.read(self.workspace/'lesson1/state.json')
                (path/'audit.json').write_text(json.dumps({'schema':'new-lesson-whole-audio-v1', 'segmentReviewSha256':state['segmentSha256'], 'bindingSha256':state['bindingSha256']}))
                return {'audit':str(path/'audit.json'), 'diagnosticPassed':True, 'releaseApproved':False}
            return {'diagnosticConsistent':True, 'releaseApproved':False}
        self.assertEqual([self.tick(runner)['phase'] for _ in range(5)], ['bound','segment','whole','held','held'])
        self.assertFalse(self.tick(runner)['releaseApproved'])

    def test_interrupted_and_bad_output_fail_closed(self):
        self.assertEqual(self.tick(lambda x: {})['phase'], 'bound')
        result = self.tick(lambda x: {'output':'/outside', 'passed':False, 'segmentAsrPassed':True})
        self.assertEqual(result['phase'], 'error')
        state = self.workspace/'lesson1/state.json'
        data = watch.read(state); data['phase'] = 'running-segment'; state.write_text(json.dumps(data))
        self.assertEqual(self.tick(lambda x: self.fail('must not retry'))['phase'], 'interrupted-held')

    def test_limited_runner_declares_resource_caps(self):
        result = unittest.mock.Mock(returncode=0, stdout=b'{"ok":true}\n')
        with patch.object(watch.subprocess, 'run', return_value=result) as run:
            self.assertTrue(watch.run_limited(['/some/diagnostic'])['ok'])
        self.assertIn('MemoryMax=4G', run.call_args.args[0])
        self.assertIn('CPUQuota=150%', run.call_args.args[0])

    def test_changed_binding_never_resumes(self):
        self.assertEqual(self.tick(lambda x: {})['phase'], 'bound')
        self.binding_patch.stop()
        self.binding_patch = patch.object(watch.binding_tool, 'build', return_value={'episodeSha256':'changed'})
        self.binding_patch.start()
        with self.assertRaises(ValueError): self.tick(lambda x: self.fail('must not run'))

    def test_failed_segment_review_is_preserved_as_held(self):
        self.assertEqual(self.tick(lambda x: {})['phase'], 'bound')
        def runner(command):
            path = self.batch/'private-lesson-reviews'/'held'; path.mkdir(parents=True)
            (path/'results.json').write_text(json.dumps({'schema':'new-lesson-segment-review-v1', 'segmentAsrPassed':False}))
            return {'output':str(path), 'passed':False, 'segmentAsrPassed':False}
        self.assertEqual(self.tick(runner)['phase'], 'held')
        state = watch.read(self.workspace/'lesson1/state.json')
        self.assertEqual(state['segmentSha256'], watch.digest(state['segmentPath']))
        self.assertFalse(state['releaseApproved'])
        self.assertEqual(self.tick(lambda x: self.fail('must not retry'))['phase'], 'held')


if __name__ == '__main__': unittest.main()
