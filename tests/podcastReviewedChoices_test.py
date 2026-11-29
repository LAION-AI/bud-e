import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'; sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('reviewed_choices_test', SCRIPTS / 'plan-reviewed-lesson-choices.py')
planner = importlib.util.module_from_spec(spec); spec.loader.exec_module(planner)


class ChoicesTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(); self.folder = Path(self.temporary.name)
        self.mapping = [{'sourceTurn': 4, 'firstTurn': 0, 'endTurn': 2, 'replacementText': 'Nicht drei. Vier Katzen.'}]
        refs = []
        for turn, text in enumerate(('Nicht drei.', 'Vier Katzen.')):
            clip = self.folder / ('turn-%04d.wav' % turn); clip.write_bytes(b'PCM' + bytes([turn]))
            words = [{'word': word, 'start': .2 + i * .2, 'end': .3 + i * .2} for i, word in enumerate(text.split())]
            proof = {'turn': turn, 'sourceTurn': 4, 'text': text, 'clipSha256': planner.cache.digest(clip),
                     'whisperWords': words, 'parakeetWords': words, 'duration': 1., 'quietIntervals': [[0., .15], [.6, 1.]],
                     'diagnosticPassed': True}
            path = self.folder / ('turn-%04d-proof.json' % turn); path.write_text(json.dumps(proof))
            refs.append({'turn': turn, 'sourceTurn': 4, 'proofSha256': planner.cache.digest(path),
                         'clipSha256': planner.cache.digest(clip), 'diagnosticPassed': True})
        self.summary = self.folder / 'results.json'; self.summary.write_text(json.dumps({'turnProofs': refs}))

    def tearDown(self): self.temporary.cleanup()

    def test_complete_group_is_candidate_not_release(self):
        self.assertTrue(planner.candidate_group(self.summary, 4, self.mapping))
        self.assertFalse(planner.candidate_group(self.summary, 5, self.mapping))

    def test_missing_or_failed_final_chunk_never_selects_partial_group(self):
        original = planner.read(self.summary)
        for refs in (original['turnProofs'][:1], [original['turnProofs'][0], {**original['turnProofs'][1], 'diagnosticPassed': False}]):
            self.summary.write_text(json.dumps({'turnProofs': refs}))
            self.assertFalse(planner.candidate_group(self.summary, 4, self.mapping))

    def test_changed_clip_is_not_candidate(self):
        (self.folder / 'turn-0001.wav').write_bytes(b'different')
        self.assertFalse(planner.candidate_group(self.summary, 4, self.mapping))

    def test_planner_hook_preserves_valid_qa_and_reports_failures(self):
        work = self.folder / 'work'; work.mkdir(); workspace = self.folder / 'qa'; workspace.mkdir()
        directory = workspace / 'retake'; directory.mkdir()
        source = 'lesson-' + 'a' * 64
        state = {'phase': 'needs-turn-resolution', 'reviewSha256': 'b' * 64, 'evidence': {'source_task_id': source}}
        planner.qa.atomic(directory / 'state.json', state)
        def fail(*args, **kwargs): return SimpleNamespace(returncode=1, stdout=b'', stderr=b'visible planner failure')
        planner.qa.plan_one_montage(work, workspace, fail)
        after = planner.read(directory / 'state.json')
        self.assertEqual(after['phase'], 'needs-turn-resolution'); self.assertIn('visible', after['montagePlannerError'])
        self.assertGreater(after['montageRetryAfter'], planner.qa.time.time())

    def test_new_scoped_editorial_decision_replans_without_rerunning_asr(self):
        work = self.folder / 'work'; work.mkdir(); workspace = self.folder / 'qa'; workspace.mkdir()
        directory = workspace / 'retake'; directory.mkdir()
        source = 'lesson-' + 'a' * 64
        state = {'phase': 'needs-turn-resolution', 'reviewSha256': 'b' * 64,
                 'montagePlannedForReviewSha256': 'b' * 64, 'evidence': {'source_task_id': source}}
        planner.qa.atomic(directory / 'state.json', state)
        calls = []
        def success(*args, **kwargs):
            calls.append(args)
            parent = workspace / 'montage-plans' / source; parent.mkdir(parents=True, exist_ok=True)
            planner.qa.atomic(parent / 'plan.json', {'taskId': source, 'preflightPassed': False,
                'candidateCoverage': 2, 'requiredSpeechTurns': 2, 'unresolvedSourceTurns': []})
            return SimpleNamespace(returncode=0, stdout=json.dumps({'taskId': source}).encode(), stderr=b'')
        planner.qa.plan_one_montage(work, workspace, success)
        self.assertEqual(calls, [])
        (work / 'editorial-audio-variants-v1.json').write_text('{"newDecision":true}')
        planner.qa.plan_one_montage(work, workspace, success)
        self.assertEqual(len(calls), 1)
        planner.qa.plan_one_montage(work, workspace, success)
        self.assertEqual(len(calls), 1)
        self.assertEqual(planner.read(directory / 'state.json')['reviewSha256'], 'b' * 64)


if __name__ == '__main__': unittest.main()
