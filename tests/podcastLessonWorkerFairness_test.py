import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'; sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('lesson_fairness_test', SCRIPTS / 'watch-new-lesson-qa.py')
worker = importlib.util.module_from_spec(spec); spec.loader.exec_module(worker)


class FairnessTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(); self.root = Path(self.temporary.name)
        self.work = self.root / 'work'; self.work.mkdir(); self.workspace = self.root / 'qa'; self.workspace.mkdir()
        self.plans = []
        for name in ('first', 'second'):
            folder = self.workspace / 'montage-plans' / name; folder.mkdir(parents=True)
            plan = folder / 'plan.json'; plan.write_text(json.dumps({'taskId': name, 'choicesPath': 'synthetic', 'unresolvedSourceTurns': []}))
            self.plans.append(plan)
        self.calls = []

    def tearDown(self): self.temporary.cleanup()

    def runner(self, command, **kwargs):
        self.calls.append(command)
        if len(self.calls) == 1: return SimpleNamespace(returncode=1, stdout=b'', stderr=b'visible per-source failure')
        return SimpleNamespace(returncode=0, stdout=b'{"phase":"pcm-ready"}\n', stderr=b'')

    def test_failed_assembly_is_visible_and_does_not_starve_next_complete_lesson(self):
        worker.assemble_one_montage(self.work, self.workspace, self.runner)
        self.assertEqual(len(self.calls), 2)
        failure = worker.read(self.plans[0].parent / 'assembly-progress.json')
        self.assertEqual(failure['phase'], 'launch-error-backoff'); self.assertGreater(failure['retryAfter'], worker.time.time())
        self.assertEqual(worker.read(self.plans[1].parent / 'assembly-progress.json')['phase'], 'pcm-ready')

    def test_failed_activation_is_visible_and_does_not_starve_next_verified_lesson(self):
        for plan in self.plans:
            worker.atomic(plan.parent / 'assembly-progress.json', {'phase': 'assets-ready-awaiting-metadata', 'assemblyStatePath': 'synthetic'})
        worker.activate_one_montage(self.work, self.workspace, self.runner)
        self.assertEqual(len(self.calls), 2)
        failure = worker.read(self.plans[0].parent / 'assembly-progress.json')
        self.assertIn('visible', failure['activationLaunchError']); self.assertGreater(failure['activationRetryAfter'], worker.time.time())

    def test_quality_hold_does_not_starve_next_complete_lesson(self):
        calls=[]
        def run(command,**kwargs):
            calls.append(command)
            payload={'phase':'held-quality-review','diagnosticReason':'Unverified word'} if len(calls)==1 else {'phase':'pcm-ready'}
            return SimpleNamespace(returncode=0,stdout=json_bytes(payload),stderr=b'')
        def json_bytes(value):return json.dumps(value).encode()+b'\n'
        worker.assemble_one_montage(self.work,self.workspace,run)
        self.assertEqual(len(calls),2)
        self.assertEqual(worker.read(self.plans[0].parent/'assembly-progress.json')['phase'],'held-quality-review')
        self.assertEqual(worker.read(self.plans[1].parent/'assembly-progress.json')['phase'],'pcm-ready')


if __name__ == '__main__': unittest.main()
