import copy
import importlib.util
import sys
import tempfile
import json
import io
import types
from unittest.mock import patch
from contextlib import redirect_stdout
import unittest
from pathlib import Path

scripts=Path(__file__).resolve().parents[1]/'scripts';sys.path.insert(0,str(scripts))
spec=importlib.util.spec_from_file_location('lesson_retake_review_test',scripts/'review-new-lesson-retakes.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class RetakeReviewTest(unittest.TestCase):
    def setUp(self):
        self.episode={'language':'de','options':{'best_of':8},'turns':[
            {'type':'speech','text':'Diese Zahl ist nicht dreizehn.'},
            {'type':'speech','text':'Ein anderer Text bleibt vollständig.'}]}
        self.mapping=[{'kind':'retake','reviewKind':'lesson-turn-retake','sourceTurn':5,'firstTurn':0,'endTurn':1,'replacementText':self.episode['turns'][0]['text']},
                      {'kind':'retake','reviewKind':'lesson-turn-retake','sourceTurn':7,'firstTurn':1,'endTurn':2,'replacementText':self.episode['turns'][1]['text']}]
        self.report={'job':{'state':'completed'},'script':copy.deepcopy(self.episode),'timeline':[
            {'turn':0,'start_s':.2,'end_s':2.,'text':self.episode['turns'][0]['text']},
            {'turn':1,'start_s':2.2,'end_s':4.,'text':self.episode['turns'][1]['text']}]}
    def test_complete_timeline_and_quiet(self):
        timeline=module.validate_timeline(self.episode,self.mapping,self.report)
        self.assertEqual(len(module.check_quiet([[0,.2],[2,2.2],[4,4.2]],4.2,timeline)),3)
    def test_duplicate_missing_or_forged_turn_rejected(self):
        for mutate in ('duplicate','omitted','report','legacy','overlap'):
            mp=copy.deepcopy(self.mapping);rp=copy.deepcopy(self.report)
            if mutate=='duplicate':mp[1]['sourceTurn']=5
            if mutate=='omitted':mp.pop()
            if mutate=='report':rp['timeline'][1]['turn']=0
            if mutate=='legacy':del mp[0]['reviewKind']
            if mutate=='overlap':rp['timeline'][1]['start_s']=1.9
            with self.assertRaises(ValueError):module.validate_timeline(self.episode,mp,rp)
    def test_gap_noise_or_long_silence_rejected(self):
        timeline=self.report['timeline']
        with self.assertRaises(ValueError):module.check_quiet([[0,.2],[2,2.08],[2.12,2.2],[4,4.2]],4.2,timeline)
        with self.assertRaises(ValueError):module.check_quiet([[0,1.2]],4.2,timeline)
    def test_exact_numbers_negation_tails_and_timestamps(self):
        def words(*tokens):return [{'word':w,'start':i*.2,'end':i*.2+.1} for i,w in enumerate(tokens)]
        text='Diese Zahl ist nicht dreizehn.'
        self.assertTrue(module.exact(text,words('Diese','Zahl','ist','nicht','dreizehn.'),2))
        for observed in (('Diese','Zahl','ist','dreizehn.'),('Diese','Zahl','ist','nicht','vierzehn.'),
                         ('Diese','Zahl','ist','nicht','dreizehn.','dreizehn.')):
            self.assertFalse(module.exact(text,words(*observed),2))
        bad=words('Diese','Zahl','ist','nicht','dreizehn.');bad[-1]['end']=3
        self.assertFalse(module.exact(text,bad,2))
    def test_numpy_timestamps_without_relaxing_numeric_safety(self):
        import numpy as np
        text='Nicht sieben.'
        words=[{'word':'Nicht','start':np.float64(.1),'end':np.float64(.3)},
               {'word':'sieben.','start':np.float64(.4),'end':np.float64(.6)}]
        self.assertTrue(module.exact(text,words,1.0))
        for value in (True, np.float64(float('nan')), np.float64(float('inf')), '0.1', np.float64(-.1)):
            bad=copy.deepcopy(words);bad[0]['start']=value
            self.assertFalse(module.exact(text,bad,1.0))
        for value in (np.float64(.05),np.float64(1.2)):
            bad=copy.deepcopy(words);bad[-1]['end']=value
            self.assertFalse(module.exact(text,bad,1.0))
        self.assertFalse(module.exact(text,words[1:],1.0))
    def test_task_marker_and_materialization_are_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);work=root/'work';td=work/'tasks/task';td.mkdir(parents=True)
            batch=root/'batch';batch.mkdir()
            order={'version':1,'language':'de','bestOf':8,'servers':[
                {'id':'new','base':'https://example.com','initialWeight':1},
                {'id':'old','base':'https://example.org','initialWeight':1}],
                'tasks':[{'id':'task','kind':'retake','reviewKind':'lesson-turn-retake',
                          'batchFolder':str(batch),'episodeSha256':'a'*64}]}
            (work/'order.json').write_text(json.dumps(order))
            for folder in (td,batch):
                (folder/'original.mp3').write_bytes(b'audio');(folder/'report.json').write_text('{}')
            manifest={'audioSha256':module.digest(batch/'original.mp3'),'reportSha256':module.digest(batch/'report.json')}
            (td/'materialized.json').write_text(json.dumps(manifest))
            (td/'receipt.local.json').write_text(json.dumps({'server':'new','base':'https://example.com','job_id':'job','job_token':'secret','digest':'a'*64}))
            (td/'materialization.local.json').write_text(json.dumps({**manifest,'base':'https://example.com','job_id':'job'}))
            self.assertEqual(module.check_task(work,'task',batch,'a'*64,td/'materialized.json'),td)
            order['tasks'][0].pop('reviewKind');(work/'order.json').write_text(json.dumps(order))
            with self.assertRaises(ValueError):module.check_task(work,'task',batch,'a'*64,td/'materialized.json')
            with self.assertRaises(ValueError):module.check_task(work,'../task',batch,'a'*64,td/'materialized.json')

    def test_selective_scope_preserves_per_clip_limit_and_quiet_gaps(self):
        timeline=[{'start_s':0.0,'end_s':2.0},{'start_s':2.4,'end_s':4.4}]
        quiet=[[1.4,2.6]]
        with self.assertRaises(ValueError):module.check_quiet(quiet,4.4,timeline)
        self.assertEqual(module.check_scoped_quiet(quiet,4.4,timeline),[(0.0,0.0),(2.0,2.4),(4.4,4.4)])
        self.assertTrue(module.scoped_clip_quiet([[0,.2],[1.4,2.0]],2.0))
        self.assertFalse(module.scoped_clip_quiet([[0,.2],[.7,1.9],[1.9,2.0]],2.0))
        self.assertFalse(module.scoped_clip_quiet([[.2,.4],[1.8,2.0]],2.0))
        with self.assertRaises(ValueError):module.check_scoped_quiet([[1.4,2.1]],4.4,timeline)

    def test_float_equivalent_frame_boundary_is_not_one_sample_overhang(self):
        duration=148.84
        timeline=[{'start_s':0.0,'end_s':148.84000000000006}]
        self.assertTrue(module.same_pcm_frame_boundary(timeline[0]['end_s'],duration))
        for check in (module.check_quiet,module.check_scoped_quiet):
            self.assertEqual(len(check([],duration,timeline)),2)
            with self.assertRaises(ValueError):check([],duration,[{'start_s':0.,'end_s':duration+1/16000}])
            with self.assertRaises(ValueError):check([],duration,[{'start_s':0.,'end_s':duration+1e-8}])
            with self.assertRaises(ValueError):check([],duration,[{'start_s':0.,'end_s':duration-.02}])
        self.assertFalse(module.same_pcm_frame_boundary(1.00002,1.0000199999999999))
        self.assertFalse(module.same_pcm_frame_boundary(True,1.0))

    def test_retake_order_snapshot_append_only_and_receipt_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);root.chmod(0o700);work=root/'work';td=work/'tasks/task';td.mkdir(parents=True)
            receipt=td/'receipt.local.json';receipt.write_text('{"job":"old"}')
            order={'version':1,'language':'de','bestOf':8,'servers':[{'id':'new','base':'https://example.com','initialWeight':1},
                   {'id':'old','base':'https://example.org','initialWeight':1}],
                   'tasks':[{'id':'task','kind':'retake','reviewKind':'lesson-turn-retake',
                             'batchFolder':str(root/'batch'),'episodeSha256':'a'*64}]}
            current=work/'order.json';current.write_text(json.dumps(order))
            pins={'retakeOrderSha256':module.digest(current),'retakeReceiptSha256':module.digest(receipt)}
            with patch.object(module,'PRIVATE',root):
                self.assertEqual(module.retake_order_evidence(work,pins,'task'),{'retakeOrderSha256':current})
                snap=root/'order-snapshot.json';snap.write_bytes(current.read_bytes());snap.chmod(0o600)
                receipts=root/'receipts.json';receipts.write_text(json.dumps({'schema':'fleet-receipt-snapshot-v1',
                    'orderSha256':pins['retakeOrderSha256'],'receipts':{'task':pins['retakeReceiptSha256']}}));receipts.chmod(0o600)
                pins.update(retakeOrderSnapshotPath=str(snap),retakeReceiptSnapshotPath=str(receipts),
                            retakeReceiptSnapshotSha256=module.digest(receipts))
                self.assertEqual(module.retake_order_evidence(work,pins,'task')['retakeOrderSha256'],snap)
                order['tasks'].append({'id':'later','kind':'retake','reviewKind':'lesson-turn-retake',
                                       'batchFolder':str(root/'other'),'episodeSha256':'b'*64})
                current.write_text(json.dumps(order))
                self.assertEqual(module.retake_order_evidence(work,pins,'task')['retakeOrderSha256'],snap)
                order['tasks'][0]['episodeSha256']='c'*64;current.write_text(json.dumps(order))
                with self.assertRaises(ValueError):module.retake_order_evidence(work,pins,'task')
                order['tasks'][0]['episodeSha256']='a'*64;current.write_text(json.dumps(order))
                receipt.write_text('{"job":"changed"}')
                with self.assertRaises(ValueError):module.retake_order_evidence(work,pins,'task')
                with self.assertRaises(ValueError):module.retake_order_evidence(work,{**pins,'retakeReceiptSnapshotPath':None},'task')

    def test_synthetic_end_to_end_no_real_asr_or_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);work=root/'work';td=work/'tasks/task';td.mkdir(parents=True)
            batch=root/'batch';batch.mkdir(mode=0o700)
            files={name:root/(name+'.json') for name in ('binding','segment','selection','source-pins','source-selection','retake-pins','baseline')}
            for p in files.values():p.write_text('{}');p.chmod(0o600)
            original=root/'original';original.mkdir(); sourcework=root/'sourcework';sourcework.mkdir()
            (batch/'episode.json').write_text(json.dumps(self.episode));(batch/'mapping.json').write_text(json.dumps(self.mapping))
            prov={'schema':'new-lesson-retake-preparation-v1','reviewKind':'lesson-turn-retake','lessonId':'a/b/c',
                  'sourceBindingSha256':'b'*64,'segmentReviewSha256':'c'*64,'adoptionAllowed':False}
            prov.update(episodeSha256=module.digest(batch/'episode.json'),mappingSha256=module.digest(batch/'mapping.json'))
            (batch/'provenance.json').write_text(json.dumps(prov));(batch/'report.json').write_text(json.dumps(self.report))
            (batch/'original.mp3').write_bytes(b'synthetic')
            order={'version':1,'language':'de','bestOf':8,'servers':[{'id':'new','base':'https://example.com','initialWeight':1},
                   {'id':'old','base':'https://example.org','initialWeight':1}], 'tasks':[{'id':'task','kind':'retake',
                   'reviewKind':'lesson-turn-retake','batchFolder':str(batch),'episodeSha256':prov['episodeSha256']}]}
            (work/'order.json').write_text(json.dumps(order))
            for name in ('original.mp3','report.json'):(td/name).write_bytes((batch/name).read_bytes())
            manifest={'audioSha256':module.digest(batch/'original.mp3'),'reportSha256':module.digest(batch/'report.json')}
            (td/'materialized.json').write_text(json.dumps(manifest))
            (td/'receipt.local.json').write_text(json.dumps({'server':'new','base':'https://example.com','job_id':'job','job_token':'secret','digest':prov['episodeSha256']}))
            (td/'materialization.local.json').write_text(json.dumps({**manifest,'base':'https://example.com','job_id':'job'}))
            for p in (td/'materialized.json',):p.chmod(0o600)
            td.chmod(0o700)
            paths={'episodeSha256':batch/'episode.json','mappingSha256':batch/'mapping.json','provenanceSha256':batch/'provenance.json',
                   'audioSha256':batch/'original.mp3','reportSha256':batch/'report.json','materializedSha256':td/'materialized.json',
                   'retakeOrderSha256':work/'order.json','retakeReceiptSha256':td/'receipt.local.json','retakeIntentSha256':td/'materialization.local.json'}
            files['retake-pins'].write_text(json.dumps({k:module.digest(v) for k,v in paths.items()}))
            args=['review','--original-batch',str(original),'--original-binding',str(files['binding']),'--original-segment',str(files['segment']),
                  '--retake-selection',str(files['selection']),'--source-fleet-work',str(sourcework),'--source-pins',str(files['source-pins']),
                  '--source-selection',str(files['source-selection']),'--retake-batch',str(batch),'--retake-fleet-work',str(work),
                  '--retake-manifest',str(td/'materialized.json'),'--retake-pins',str(files['retake-pins']),'--model-baseline',str(files['baseline']),
                  '--source-task-id','source','--retake-task-id','task','--retake-pins-sha256',module.digest(files['retake-pins']),
                  '--model-baseline-sha256','d'*64]
            mapping=copy.deepcopy(self.mapping)
            for row in mapping:row.update(sourceLessonId='a/b/c',sourceClipSha256='e'*64,sourceBindingSha256='b'*64,
                                           segmentReviewSha256='c'*64,editorialRevision=None)
            (batch/'mapping.json').write_text(json.dumps(mapping));prov['mappingSha256']=module.digest(batch/'mapping.json')
            (batch/'provenance.json').write_text(json.dumps(prov))
            files['retake-pins'].write_text(json.dumps({k:module.digest(v) for k,v in paths.items()}));args[args.index('--retake-pins-sha256')+1]=module.digest(files['retake-pins'])
            base_prov={k:v for k,v in prov.items() if k not in ('episodeSha256','mappingSha256')}
            def fake_recognize(_w,_p,path):
                turn=int(Path(path).stem.split('-')[-1]);text=self.episode['turns'][turn]['text'];parts=text.split()
                words=[{'word':w,'start':i*.2,'end':i*.2+.1} for i,w in enumerate(parts)]
                return words,copy.deepcopy(words),1.8,[]
            def fake_samples(path):return [0]*(67200 if Path(path)==batch/'original.mp3' else 28800)
            def fake_quiet(samples,minimum=.01):return [[0,.2],[2,2.2],[4,4.2]] if len(samples)==67200 else []
            def fake_command(cmd):Path(cmd[-1]).write_bytes(b'clip');return b''
            fake_fw=types.SimpleNamespace(WhisperModel=lambda *a,**kw:object())
            with patch.object(sys,'argv',args), patch.dict(sys.modules,{'faster_whisper':fake_fw}), patch.object(module,'PRIVATE',root), \
                 patch.object(module,'check_limits'), patch.object(module.prepare,'build',return_value=(self.episode,mapping,base_prov)), \
                 patch.object(module.live,'verify_model_baseline'), patch.object(module.fleet.asr,'build_model',return_value=object()), \
                 patch.object(module.fleet,'samples',side_effect=fake_samples), patch.object(module.fleet.cleanup,'quiet_intervals',side_effect=fake_quiet), \
                 patch.object(module.fleet,'recognize',side_effect=fake_recognize), patch.object(module.fleet,'command',side_effect=fake_command), \
                 redirect_stdout(io.StringIO()) as output:
                path_keys={'original_batch','original_binding','original_segment','retake_selection','source_fleet_work',
                           'source_pins','source_selection','retake_batch','retake_fleet_work','retake_manifest','retake_pins','model_baseline'}
                values={args[i][2:].replace('-','_'):args[i+1] for i in range(1,len(args),2)}
                ns=types.SimpleNamespace(**{k:Path(v) if k in path_keys else v for k,v in values.items()})
                episode,mapped,provenance,timeline,task_dir,verified_inputs=module.verify_retake(ns)
                self.assertEqual((episode,mapped,provenance,task_dir),(self.episode,mapping,prov,td))
                self.assertEqual(len(timeline),2);self.assertEqual(verified_inputs,paths)
                original_audio=(batch/'original.mp3').read_bytes()
                (batch/'original.mp3').write_bytes(b'mutated')
                with self.assertRaisesRegex(ValueError,'hash mismatch'):module.verify_retake(ns)
                (batch/'original.mp3').write_bytes(original_audio)
                with patch.object(module.prepare,'build',return_value=(self.episode,[],base_prov)):
                    with self.assertRaisesRegex(ValueError,'cannot be reconstructed'):module.verify_retake(ns)
                bad=types.SimpleNamespace(**{**vars(ns),'retake_task_id':'../foreign'})
                with self.assertRaisesRegex(ValueError,'Unsafe'):module.verify_retake(bad)
                module.main()
            summary=json.loads((Path(json.loads(output.getvalue())['output'])/'results.json').read_text())
            self.assertTrue(summary['diagnosticPassed']);self.assertFalse(summary['adoptionAllowed'])
            self.assertEqual(len(summary['turnProofs']),2)


if __name__=='__main__':unittest.main()
