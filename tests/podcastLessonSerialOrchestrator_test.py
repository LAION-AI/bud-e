import hashlib
import contextlib
import io
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
spec = importlib.util.spec_from_file_location('lesson_serial', ROOT/'scripts/orchestrate-new-lesson-reviews.py')
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)


class SerialTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name); self.root.chmod(0o700)
        self.work = self.root/'work'; self.work.mkdir(mode=0o700)
        self.old = {'servers':[], 'tasks':[]}; self.task = {'id':'lesson-a','kind':'lesson','batchFolder':str(self.root/'batch'),'episodeSha256':'a'*64}
        self.current = {'servers':[], 'tasks':[self.task]}
        self.prep = {'batches':[{'id':'L','batchFolder':self.task['batchFolder'],'episodeSha256':'a'*64,'reviewArtifactSha256':'b'*64}]}
        self.selection = {'paths':[{'id':'L'}]}
        self.old_path = self.put('old.json', self.old)
        self.prep_path = self.put('prep.json', self.prep)
        self.selection_path = self.put('selection.json', self.selection)
        self.proposal = {'schema':'new-lesson-fleet-patch-proposal-v1','applied':False,'orderSha256':m.digest(self.old_path),'preparationSha256':m.digest(self.prep_path),'tasks':[self.task],'evidence':[{'id':'lesson-a','lessonId':'L','reviewArtifactSha256':'b'*64}]}
        self.proposal_path = self.put('proposal.json', self.proposal)
        self.entry = {k:{'path':str(p),'sha256':m.digest(p)} for k,p in [('preparation',self.prep_path),('selection',self.selection_path),('proposal',self.proposal_path),('proposalOrderSnapshot',self.old_path)]}
        self.private = patch.object(m, 'PRIVATE', self.root); self.private.start()
        self.validate = patch.object(m.binding.fleet, 'validate_order', return_value=None); self.validate.start()

    def tearDown(self): self.validate.stop(); self.private.stop(); self.tmp.cleanup()
    def put(self, name, value):
        p=self.root/name; p.write_text(json.dumps(value)); p.chmod(0o600); return p
    def test_identifies_matching_task_and_append(self):
        self.assertEqual(m.identify(self.entry,self.work,self.current)[0][0], 'lesson-a')
        extended = {**self.current, 'tasks':self.current['tasks']+[{'id':'other'}]}
        self.assertEqual(len(m.identify(self.entry,self.work,extended)), 1)
    def test_rejects_baseline_mutation_and_mismatched_task(self):
        self.assertRaises(ValueError,m.identify,self.entry,self.work,{**self.current,'servers':[{'id':'changed'}]})
        self.assertRaises(ValueError,m.identify,self.entry,self.work,{**self.current,'tasks':[{**self.task,'kind':'retake'}]})
    def test_hash_tamper_and_bad_reconstruction_fail(self):
        self.entry['selection']['sha256']='0'*64
        self.assertRaises(ValueError,m.identify,self.entry,self.work,self.current)
        self.entry['selection']['sha256']=m.digest(self.selection_path)
        del self.entry['proposalOrderSnapshot']
        self.proposal['orderSha256']='0'*64
        self.proposal_path.write_text(json.dumps(self.proposal)); self.entry['proposal']['sha256']=m.digest(self.proposal_path)
        self.assertRaises(ValueError,m.identify,self.entry,self.work,self.current)
    def test_reconstructed_proposal_baseline_requires_exact_bytes(self):
        del self.entry['proposalOrderSnapshot']
        order=self.work/'order.json'; order.write_text(json.dumps(self.current)); order.chmod(0o600)
        self.assertEqual(m.identify(self.entry,self.work,self.current)[0][0], 'lesson-a')
        extra = {**self.current, 'tasks':[{'id':'unexpected'},self.task]}
        self.assertRaises(ValueError,m.identify,self.entry,self.work,extra)
    def test_compact_task_line_reconstruction_and_byte_mismatch(self):
        before={'id':'old','kind':'lesson'}
        live={'servers':[],'tasks':[before,self.task]}
        old={'servers':[],'tasks':[before]}
        def formatted(tasks):
            return ('{\n  "servers": [],\n  "tasks": [\n' + ',\n'.join('    '+json.dumps(t,separators=(',',':')) for t in tasks) + '\n  ]\n}\n').encode()
        expected=formatted([before]); raw=formatted(live['tasks'])
        proposal={'tasks':[self.task],'orderSha256':hashlib.sha256(expected).hexdigest()}
        reconstructed, data=m.reconstruct_proposal_baseline(live,proposal,raw)
        self.assertEqual(reconstructed,old); self.assertEqual(data,expected)
        proposal['orderSha256']=hashlib.sha256(expected+b' ').hexdigest()
        with self.assertRaises(ValueError): m.reconstruct_proposal_baseline(live,proposal,raw)
    def test_no_retake_or_unmatched_evidence(self):
        self.proposal['tasks'][0]['reviewKind']='lesson-turn-retake'
        self.proposal_path.write_text(json.dumps(self.proposal)); self.entry['proposal']['sha256']=m.digest(self.proposal_path)
        self.assertRaises(ValueError,m.identify,self.entry,self.work,self.current)
    def test_snapshot_missing_receipt_holds_before_directory_creation(self):
        out=self.root/'bundle'
        with patch.object(m,'capture_prefix',side_effect=ValueError('missing receipt')):
            self.assertRaises(ValueError,m.bootstrap,self.work,'lesson-a',self.prep_path,self.selection_path,out)
        self.assertFalse(out.exists())
    def test_prefix_ignores_later_missing_receipts(self):
        later={'id':'later','kind':'lesson'}
        order=self.work/'order.json'; order.write_text(json.dumps({**self.current,'tasks':[self.task,later]})); order.chmod(0o600)
        tasks=self.work/'tasks'; tasks.mkdir(); taskdir=tasks/'lesson-a'; taskdir.mkdir(mode=0o700)
        receipt=taskdir/'receipt.local.json'; receipt.write_text('{"secret":"private"}'); receipt.chmod(0o600)
        data, snapshot=m.capture_prefix(self.work,'lesson-a')
        self.assertEqual([x['id'] for x in json.loads(data)['tasks']], ['lesson-a'])
        self.assertEqual(set(snapshot['receipts']), {'lesson-a'})
    def test_prefix_change_and_missing_early_receipt_fail(self):
        early={'id':'early','kind':'lesson'}
        order=self.work/'order.json'; order.write_text(json.dumps({**self.current,'tasks':[early,self.task]})); order.chmod(0o600)
        tasks=self.work/'tasks'; tasks.mkdir(); (tasks/'early').mkdir(mode=0o700); (tasks/'lesson-a').mkdir(mode=0o700)
        self.assertRaises(ValueError,m.capture_prefix,self.work,'lesson-a')
        for ident in ('early','lesson-a'):
            p=tasks/ident/'receipt.local.json'; p.write_text('{}'); p.chmod(0o600)
        real=m.watch.read; calls=[]
        def changed(path):
            value=real(path); calls.append(path)
            if len(calls)==2: value['tasks'][0]['id']='changed'
            return value
        with patch.object(m.watch,'read',side_effect=changed):
            self.assertRaises(ValueError,m.capture_prefix,self.work,'lesson-a')
    def test_existing_bundle_is_never_overwritten(self):
        out=self.root/'bundle'; out.mkdir()
        self.assertRaises(ValueError,m.bootstrap,self.work,'lesson-a',self.prep_path,self.selection_path,out)
    def test_serial_step_uses_existing_watcher_and_no_release(self):
        taskdir=self.work/'tasks'/'lesson-a'; taskdir.mkdir(parents=True)
        (taskdir/'materialized.json').write_text('{}')
        workspace=self.root/'workspace'; workspace.mkdir(mode=0o700)
        self.put('unused.json', {})
        order=self.work/'order.json'; order.write_text(json.dumps(self.current)); order.chmod(0o600)
        def fake_bootstrap(work, task_id, prep, selection, bundle, proposal_baseline, baseline_kind):
            bundle.mkdir(mode=0o700)
            baseline=bundle/'proposal-order.json'; baseline.write_bytes(proposal_baseline); baseline.chmod(0o600)
            pins=bundle/'pins.json'; pins.write_text('{}'); pins.chmod(0o600)
            config={'fleetWork':str(work),'taskId':task_id,'preparation':str(prep),'selection':str(selection),'pins':str(pins)}
            config_path=bundle/'config.json'; config_path.write_text(json.dumps(config)); config_path.chmod(0o600)
            evidence=bundle/'evidence.json'; evidence.write_text(json.dumps({'configSha256':m.digest(config_path),'pinsSha256':m.digest(pins),'proposalBaselineSha256':m.digest(baseline),'proposalBaselineKind':baseline_kind})); evidence.chmod(0o600)
        runner=lambda command: self.fail('model processes must be injected')
        with patch.object(m,'capture_prefix',return_value=(b'{}',{})), patch.object(m,'bootstrap',side_effect=fake_bootstrap), patch.object(m.watch,'tick',return_value={'phase':'bound','releaseApproved':False}) as tick:
            result=m.step({'fleetWork':str(self.work),'sources':[self.entry]},workspace,runner)
        self.assertEqual(result['phase'],'bound'); self.assertFalse(result['releaseApproved'])
        self.assertIs(tick.call_args.kwargs['runner'],runner)
        bundle=next((workspace/'lesson-a').iterdir())
        (bundle/'pins.json').write_text('{"changed":true}')
        result=m.step({'fleetWork':str(self.work),'sources':[self.entry]},workspace,runner)
        self.assertEqual((result['phase'],result['errorClass']),('error','EvidenceIntegrity'))
    def test_exact_proposal_block_rejects_reorder_interleaving_and_early_task(self):
        second={**self.task,'id':'lesson-b','batchFolder':str(self.root/'other'),'episodeSha256':'c'*64}
        self.proposal['tasks']=[self.task,second]
        self.proposal['evidence'].append({'id':'lesson-b','lessonId':'M','reviewArtifactSha256':'b'*64})
        self.prep['batches'].append({'id':'M','batchFolder':second['batchFolder'],'episodeSha256':'c'*64,'reviewArtifactSha256':'b'*64})
        self.selection['paths'].append({'id':'M'})
        for p, data, key in ((self.prep_path,self.prep,'preparation'),(self.selection_path,self.selection,'selection')):
            p.write_text(json.dumps(data)); self.entry[key]['sha256']=m.digest(p)
        self.proposal['preparationSha256']=m.digest(self.prep_path)
        self.proposal_path.write_text(json.dumps(self.proposal)); self.entry['proposal']['sha256']=m.digest(self.proposal_path)
        self.assertEqual(len(m.identify(self.entry,self.work,{**self.current,'tasks':[self.task,second]})),2)
        for tasks in ([second,self.task],[self.task,{'id':'foreign'},second],[second,{'id':'foreign'},self.task]):
            with self.assertRaises(ValueError): m.identify(self.entry,self.work,{**self.current,'tasks':tasks})
    def test_interrupted_child_never_runs_another_review(self):
        workspace=self.root/'workspace'; workspace.mkdir(mode=0o700)
        attempt=workspace/'lesson-a'/('attempt-'+'1'*32); state=attempt/'watcher'/'lesson-a'; state.mkdir(parents=True,mode=0o700)
        for path in (workspace/'lesson-a',attempt,attempt/'watcher',state): path.chmod(0o700)
        f=state/'state.json'; f.write_text('{"phase":"running-segment"}'); f.chmod(0o600)
        order=self.work/'order.json'; order.write_text(json.dumps(self.current)); order.chmod(0o600)
        with patch.object(m.watch,'tick',side_effect=AssertionError('must not start')):
            result=m.step({'fleetWork':str(self.work),'sources':[self.entry]},workspace)
        self.assertEqual(result['phase'],'interrupted-held')
    def test_missing_receipt_waits_without_consuming_attempts(self):
        workspace=self.root/'workspace'; workspace.mkdir(mode=0o700)
        order=self.work/'order.json'; order.write_text(json.dumps(self.current)); order.chmod(0o600)
        taskdir=self.work/'tasks'/'lesson-a'; taskdir.mkdir(parents=True)
        (taskdir/'materialized.json').write_text('{}')
        with patch.object(m,'capture_prefix',side_effect=m.MissingPrefixReceipt('private text')):
            results=[m.step({'fleetWork':str(self.work),'sources':[self.entry]},workspace) for _ in range(5)]
        self.assertEqual([x['holds'][0]['reason'] for x in results],['MissingPrefixReceipt']*5)
        self.assertEqual(len(list((workspace/'lesson-a').iterdir())),0)
        taskdir.chmod(0o700)
        receipt=taskdir/'receipt.local.json'; receipt.write_text('{}'); receipt.chmod(0o600)
        def create(work, task_id, prep, selection, bundle, baseline_bytes, kind):
            bundle.mkdir(mode=0o700)
            baseline=bundle/'proposal-order.json'; baseline.write_bytes(baseline_bytes); baseline.chmod(0o600)
            pins=bundle/'pins.json'; pins.write_text('{}'); pins.chmod(0o600)
            config={'fleetWork':str(work),'taskId':task_id,'preparation':str(prep),'selection':str(selection),'pins':str(pins)}
            cp=bundle/'config.json'; cp.write_text(json.dumps(config)); cp.chmod(0o600)
            evidence={'configSha256':m.digest(cp),'pinsSha256':m.digest(pins),'proposalBaselineSha256':m.digest(baseline),'proposalBaselineKind':kind}
            ep=bundle/'evidence.json'; ep.write_text(json.dumps(evidence)); ep.chmod(0o600)
        with patch.object(m,'bootstrap',side_effect=create), patch.object(m.watch,'tick',return_value={'phase':'bound','releaseApproved':False}):
            result=m.step({'fleetWork':str(self.work),'sources':[self.entry]},workspace)
        self.assertEqual(result['phase'],'bound')
    def test_partial_attempt_is_preserved_and_next_is_distinct(self):
        workspace=self.root/'workspace'; workspace.mkdir(mode=0o700)
        order=self.work/'order.json'; order.write_text(json.dumps(self.current)); order.chmod(0o600)
        taskdir=self.work/'tasks'/'lesson-a'; taskdir.mkdir(parents=True); (taskdir/'materialized.json').write_text('{}')
        prior=workspace/'lesson-a'/('attempt-'+'2'*32); prior.mkdir(parents=True,mode=0o700); prior.parent.chmod(0o700)
        marker=prior/'order.json'; marker.write_text('keep'); marker.chmod(0o600)
        def fail(work, task_id, prep, selection, bundle, baseline, kind):
            self.assertNotEqual(bundle,prior)
            raise m.MissingPrefixReceipt('secret')
        with patch.object(m,'capture_prefix',return_value=(b'{}',{})), patch.object(m,'bootstrap',side_effect=fail):
            result=m.step({'fleetWork':str(self.work),'sources':[self.entry]},workspace)
        self.assertEqual(result['holds'][0]['reason'],'MissingPrefixReceipt')
        self.assertEqual(marker.read_text(),'keep')
        self.assertEqual(len(list(prior.parent.iterdir())),1)
    def test_stale_other_manifest_task_blocks(self):
        workspace=self.root/'workspace'; workspace.mkdir(mode=0o700)
        state=workspace/'old-task'/('attempt-'+'3'*32)/'watcher'/'old-task'; state.mkdir(parents=True)
        for path in (workspace/'old-task',state.parent.parent,state.parent,state): path.chmod(0o700)
        f=state/'state.json'; f.write_text('{"phase":"running-whole"}'); f.chmod(0o600)
        order=self.work/'order.json'; order.write_text(json.dumps(self.current)); order.chmod(0o600)
        with patch.object(m.watch,'tick',side_effect=AssertionError('must not start')):
            result=m.step({'fleetWork':str(self.work),'sources':[self.entry]},workspace)
        self.assertEqual((result['taskId'],result['phase']),('old-task','interrupted-held'))
    def test_unknown_workspace_content_fails_closed(self):
        workspace=self.root/'workspace'; workspace.mkdir(mode=0o700)
        (workspace/'unexpected.json').write_text('{}')
        order=self.work/'order.json'; order.write_text(json.dumps(self.current)); order.chmod(0o600)
        result=m.step({'fleetWork':str(self.work),'sources':[self.entry]},workspace)
        self.assertEqual(result['errorClass'],'UnsafeWorkspace')
    def test_single_pinned_retake_pair_and_malicious_variants(self):
        task='lesson-0d9c73d387299974834e8529750ec752f7d900a196297094c6d9e6718cd5e5d0'
        attempt='attempt-686597eb07f04ce19820271523d0df1f'
        folder=self.root/'retake-pflanzenzelle-001'; folder.mkdir(mode=0o700)
        file=folder/'episode.json'; file.write_text('{}'); file.chmod(0o600)
        selection=self.root/'pflanzenzelle-retake-selection-001.json'; selection.write_text('{}'); selection.chmod(0o600)
        self.assertTrue(m.permitted_pflanzenzelle_artifact(task,attempt,folder))
        self.assertTrue(m.permitted_pflanzenzelle_artifact(task,attempt,selection))
        self.assertFalse(m.permitted_pflanzenzelle_artifact('other',attempt,folder))
        self.assertFalse(m.permitted_pflanzenzelle_artifact(task,'attempt-'+'0'*32,folder))
        selection.chmod(0o640); self.assertFalse(m.permitted_pflanzenzelle_artifact(task,attempt,selection)); selection.chmod(0o600)
        file.chmod(0o644); self.assertFalse(m.permitted_pflanzenzelle_artifact(task,attempt,folder)); file.chmod(0o600)
        link=folder/'link'; link.symlink_to(file); self.assertFalse(m.permitted_pflanzenzelle_artifact(task,attempt,folder))
    def test_scan_accepts_exact_pair_but_not_unrelated_file(self):
        workspace=self.root/'workspace'; workspace.mkdir(mode=0o700)
        task='lesson-0d9c73d387299974834e8529750ec752f7d900a196297094c6d9e6718cd5e5d0'
        attempt=workspace/task/'attempt-686597eb07f04ce19820271523d0df1f'; attempt.mkdir(parents=True,mode=0o700); attempt.parent.chmod(0o700)
        (attempt/'retake-pflanzenzelle-001').mkdir(mode=0o700)
        selection=attempt/'pflanzenzelle-retake-selection-001.json'; selection.write_text('{}'); selection.chmod(0o600)
        order=self.work/'order.json'; order.write_text(json.dumps(self.current)); order.chmod(0o600)
        result=m.step({'fleetWork':str(self.work),'sources':[self.entry]},workspace)
        self.assertEqual(result['phase'],'idle-or-held')
        unwanted=attempt/'other.json'; unwanted.write_text('{}'); unwanted.chmod(0o600)
        result=m.step({'fleetWork':str(self.work),'sources':[self.entry]},workspace)
        self.assertEqual(result['errorClass'],'UnsafeAttempt')
    def test_lock_conflict_returns_safe_error_and_nonzero(self):
        workspace=self.root/'workspace'; workspace.mkdir(mode=0o700)
        manifest=self.put('manifest.json',{'fleetWork':str(self.work),'sources':[]})
        out=io.StringIO()
        with patch.object(sys,'argv',['serial','--manifest',str(manifest),'--workspace',str(workspace)]), patch.object(m.fcntl,'flock',side_effect=BlockingIOError()), contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as exit_status: m.main()
        self.assertEqual(exit_status.exception.code,1)
        self.assertEqual(json.loads(out.getvalue())['errorClass'],'LockBusy')


if __name__ == '__main__': unittest.main()
