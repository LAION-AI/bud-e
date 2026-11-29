import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'; sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('assembly_resume_test', SCRIPTS / 'advance-reviewed-lesson-assembly.py')
assembly = importlib.util.module_from_spec(spec); spec.loader.exec_module(assembly)


class AssemblyResumeTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(); self.root = Path(self.temporary.name)
        self.work = self.root / 'work'; self.work.mkdir(); self.outputs = self.root / 'outputs'; self.outputs.mkdir()
        self.plan = self.root / 'plan.json'
        self.plan.write_text(json.dumps({'schema': 'new-lesson-montage-plan-v1', 'taskId': 'lesson-' + 'a' * 64,
                                       'unresolvedSourceTurns': [], 'candidateCoverage': 2, 'requiredSpeechTurns': 2, 'choicesPath': 'unused'}))
        self.bound = {'real': 'synthetic test only'}
        self.identity = patch.object(assembly, 'identity', return_value=('b' * 64, self.bound)); self.identity.start()
        self.calls = []

    def tearDown(self): self.identity.stop(); self.temporary.cleanup()

    def stage(self, plan, work, baseline, state, directory):
        phase = state.get('lastCompletePhase', 'new')
        stages = {'new': 'render', 'pcm-ready': 'verify-pcm', 'pcm-verified': 'encode', 'candidate-ready': 'verify-and-install-flat-assets'}
        stage = stages[phase]; return stage, [stage], {}

    def runner(self, command, log): self.calls.append(command); return {'synthetic': True}

    def test_completed_stages_resume_and_finished_assets_do_not_reexecute(self):
        phases = ['pcm-ready', 'pcm-verified', 'candidate-ready', 'assets-ready-awaiting-metadata']
        with patch.object(assembly, 'stage_command', side_effect=self.stage), patch.object(assembly, 'finish', side_effect=phases):
            for phase in phases:
                result = assembly.step(self.plan, self.work, self.outputs, self.runner)
                self.assertEqual(result['phase'], phase)
                self.assertFalse(result['metadataApplied']); self.assertFalse(result['releaseApproved'])
            final = assembly.step(self.plan, self.work, self.outputs, self.runner)
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(final['phase'], 'assets-ready-awaiting-metadata')
        self.assertIn('assemblyStatePath', final)

    def test_incomplete_group_never_runs_any_stage(self):
        value = assembly.read(self.plan); value['unresolvedSourceTurns'] = [1]; self.plan.write_text(json.dumps(value))
        result = assembly.step(self.plan, self.work, self.outputs, self.runner)
        self.assertEqual(result['phase'], 'awaiting-complete-turn-choices'); self.assertEqual(self.calls, [])

    def test_failed_stage_is_visible_and_backed_off_without_resetting_prior_stage(self):
        def fail(command, log): self.calls.append(command); raise ValueError('visible ASR discrepancy')
        with patch.object(assembly, 'stage_command', side_effect=self.stage):
            state = assembly.step(self.plan, self.work, self.outputs, fail)
            self.assertEqual(state['phase'], 'error-backoff'); self.assertEqual(state['lastCompletePhase'], 'new')
            self.assertIn('visible ASR', state['error'])
            again = assembly.step(self.plan, self.work, self.outputs, fail)
        self.assertEqual(again['phase'], 'error-backoff'); self.assertEqual(len(self.calls), 1)

    def test_flags_without_real_artifacts_never_pass_a_stage(self):
        for stage, payload, generated in [('render', {'diagnosticPassed': True}, {'pcmOutput': str(self.root / 'missing')}),
                                          ('verify-pcm', {'passed': True}, {}),
                                          ('encode', {'passed': True}, {'mp3Output': str(self.root / 'missing'), 'candidateOutput': str(self.root / 'missing')}),
                                          ('verify-and-install-flat-assets', {'reconstructed': True}, {'metadataPatch': str(self.root / 'missing')})]:
            with self.subTest(stage=stage), self.assertRaises((OSError, ValueError)):
                assembly.finish(stage, payload, generated)

    def test_old_repeated_content_failure_becomes_hold_without_rerender(self):
        directory=self.outputs/('lesson-'+'a'*64)/('b'*64);directory.mkdir(parents=True)
        log=directory/'step-render-old.log';log.write_text('ValueError: Whole ASR has a number/negation, extra-tail or substantive discrepancy\n')
        state={'inputKey':'b'*64,'phase':'error-backoff','lastCompletePhase':'new','attempts':21}
        assembly.save(directory/'state.json',state)
        with patch.object(assembly,'stage_command',side_effect=self.stage):
            result=assembly.step(self.plan,self.work,self.outputs,self.runner)
            self.assertEqual(result['phase'],'held-quality-review');self.assertEqual(self.calls,[])
            self.assertEqual(result['attempts'],21);self.assertNotIn('retryAfter',result)
            def fail(*args):raise assembly.AssemblyHold('Still unverified')
            again=assembly.step(self.plan,self.work,self.outputs,fail,retry_held=True)
            self.assertEqual(again['phase'],'held-quality-review')
        self.assertEqual(log.read_text(),'ValueError: Whole ASR has a number/negation, extra-tail or substantive discrepancy\n')

    def test_transient_errors_are_not_quality_holds(self):
        for text in ('BlockingIOError: Shared ASR lock busy\n','TimeoutExpired: transient error\n'):
            path=self.root/'failure.log';path.write_text(text)
            self.assertIsNone(assembly.diagnostic_hold(path))

    def test_flat_asset_ready_requires_both_real_hashes_and_still_no_metadata_activation(self):
        public = self.root / 'public'; public.mkdir()
        names = []
        for data, extension in ((b'MP3', 'mp3'), (b'Transcript', 'txt')):
            digest = assembly.hashlib.sha256(data).hexdigest(); name = 'sha256-' + digest + '.' + extension
            (public / name).write_bytes(data); names.append(name)
        patch_path = self.root / 'metadata.patch'; patch_path.write_bytes(b'patch')
        payload = {'reconstructed': True, 'publication': {'audio': names[0], 'transcript': names[1],
                    'patchSha256': assembly.cache.digest(patch_path), 'metadataApplied': False}}
        with patch.object(assembly, 'PUBLIC', public):
            self.assertEqual(assembly.finish('verify-and-install-flat-assets', payload, {'metadataPatch': str(patch_path)}),
                             'assets-ready-awaiting-metadata')
            (public / names[1]).write_bytes(b'changed')
            with self.assertRaises(ValueError): assembly.finish('verify-and-install-flat-assets', payload, {'metadataPatch': str(patch_path)})

    def test_post_encode_update_reuses_pcm_only_before_a_new_independent_check(self):
        parent=self.outputs/'lesson'; parent.mkdir(); old=parent/'old';old.mkdir(); new=parent/'new';new.mkdir()
        pcm=old/'pcm';pcm.mkdir();(pcm/'assembled.wav').write_bytes(b'actual unchanged PCM')
        (pcm/'proof.json').write_text(json.dumps({'schema':'new-lesson-mixed-splice-diagnostic-v1',
            'audioSha256':assembly.cache.digest(pcm/'assembled.wav')}))
        before={'inputs':{'choices':'same'},'modelBaselineSha256':'same',
                'helpers':{'render-new-lesson-splice.py':'same','verify-new-lesson-mixed-mp3.py':'old'}}
        after={**before,'helpers':{**before['helpers'],'verify-new-lesson-mixed-mp3.py':'new','podcast_codec_fidelity.py':'new'}}
        (old/'inputs.json').write_text(json.dumps(before));(old/'state.json').write_text(json.dumps({'pcmOutput':str(pcm),'lastCompletePhase':'pcm-verified'}))
        reused=assembly.reusable_pcm(new,after)
        self.assertEqual(reused['lastCompletePhase'],'pcm-ready')
        self.assertNotIn('candidateOutput',reused)
        after['helpers']['render-new-lesson-splice.py']='changed'
        self.assertIsNone(assembly.reusable_pcm(new,after))


if __name__ == '__main__': unittest.main()
