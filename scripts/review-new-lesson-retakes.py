"""Offline source-bound review of materialized new-lesson turn retakes.

This reviewer never adopts or approves. It rebuilds the preparation from the
original lesson evidence, validates the marked Fleet task and exact completed
timeline, and independently recognizes every raw speech clip. No audio edits
or fades are made. Inputs and outputs stay private; model origin, editorial
identity and human listening are not authenticated by this tool.
"""
import argparse
import fcntl
import hashlib
import importlib.util
import json
import math
import numbers
import os
from pathlib import Path
import re
import tempfile
import podcast_lesson_cache as cache

HERE=Path(__file__).resolve().parent
def load(name,filename):
    spec=importlib.util.spec_from_file_location(name,HERE/filename)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module
prepare=load('lesson_retake_prepare_review','prepare-new-lesson-retakes.py')
review=prepare.review
fleet=review.fleet
live=load('lesson_retake_model_baseline','diagnose-new-lesson-live-asr.py')
PRIVATE=fleet.PRIVATE
WHISPER=fleet.WHISPER_SMALL
PARAKEET=PRIVATE/'audio-cleanup-20261115/parakeet-int8'


def digest(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def read(path):return json.loads(Path(path).read_bytes())


def exact(text,words,duration):
    if not isinstance(words,list) or not words or not isinstance(duration,(int,float)) or isinstance(duration,bool) or not math.isfinite(duration) or duration<=0:
        return False
    previous=-1.0
    for w in words:
        if not isinstance(w,dict) or not isinstance(w.get('word'),str):return False
        a,b=w.get('start'),w.get('end')
        if any(isinstance(x,bool) or not isinstance(x,numbers.Real) or not math.isfinite(x) for x in (a,b)) or not 0<=a<b<=duration+.02 or a<previous:
            return False
        previous=a
    try:return review.exact(text,words)
    except (KeyError,TypeError,ValueError,IndexError):return False


def validate_timeline(episode,mapping,report):
    """Bounded, exact one-to-one turn coverage; no legacy inventory indices."""
    if not isinstance(episode,dict) or episode.get('language')!='de' or episode.get('options',{}).get('best_of')!=8:
        raise ValueError('Only German Best-of-8')
    if report.get('job',{}).get('state')!='completed' or not fleet.review.report_script_matches(report.get('script'),episode):
        raise ValueError('Completed report script mismatch')
    turns=episode.get('turns');timeline=report.get('timeline')
    if (not isinstance(turns,list) or not 1<=len(turns)<=1000 or any(not isinstance(t,dict) or t.get('type')!='speech' or
        not isinstance(t.get('text'),str) or not t['text'].strip() for t in turns)):
        raise ValueError('Invalid retake speech turns')
    if not isinstance(mapping,list) or not 1<=len(mapping)<=100 or not isinstance(timeline,list):
        raise ValueError('Invalid mapping or timeline')
    if [t.get('turn') for t in timeline]!=list(range(len(turns))):raise ValueError('Missing, duplicate or reordered report turns')
    end=0.0
    for t in timeline:
        a,b=t.get('start_s'),t.get('end_s')
        if (any(type(x) not in (int,float) or not math.isfinite(x) for x in (a,b)) or a<end or a<0 or b<=a or
                t.get('text')!=turns[t['turn']]['text']):raise ValueError('Invalid report interval or text')
        end=b
    seen=set();next_turn=0
    for m in mapping:
        if not isinstance(m,dict) or m.get('kind')!='retake' or m.get('reviewKind')!='lesson-turn-retake':
            raise ValueError('Not a lesson turn retake')
        a,b,source=m.get('firstTurn'),m.get('endTurn'),m.get('sourceTurn')
        if (type(a) is not int or type(b) is not int or type(source) is not int or source<0 or source in seen or
                a!=next_turn or not a<b<=len(turns) or ' '.join(turns[i]['text'] for i in range(a,b))!=m.get('replacementText')):
            raise ValueError('Duplicate source, missing or reordered retake mapping')
        seen.add(source);next_turn=b
    if next_turn!=len(turns):raise ValueError('Unmapped retake speech')
    return timeline


def same_pcm_frame_boundary(a,b,rate=16000):
    """Only absorb floating rounding at an identical exact sample boundary."""
    if any(type(x) not in (int,float) or not math.isfinite(x) or x<0 for x in (a,b)):
        return False
    frame_a,frame_b=round(a*rate),round(b*rate)
    if frame_a!=frame_b:return False
    boundary=frame_a/rate
    tolerance=4*max(math.ulp(float(a)),math.ulp(float(b)),math.ulp(boundary))
    return abs(a-boundary)<=tolerance and abs(b-boundary)<=tolerance and abs(a-b)<=tolerance


def check_quiet(quiet,duration,timeline):
    if not math.isfinite(duration) or duration<=0 or timeline[-1]['end_s']>duration+.01:
        raise ValueError('Timeline exceeds recording')
    previous=0.0
    for a,b in quiet:
        if not (math.isfinite(a) and math.isfinite(b) and 0<=a<b<=duration+.011 and a>=previous):raise ValueError('Invalid quiet intervals')
        if b-a>1:raise ValueError('Recording has silence longer than one second')
        previous=b
    gaps=[(0.0,timeline[0]['start_s'])]+[(a['end_s'],b['start_s']) for a,b in zip(timeline,timeline[1:])]+[(timeline[-1]['end_s'],duration)]
    for a,b in gaps:
        if (b<a and not same_pcm_frame_boundary(a,b)) or (b-a>.01 and not any(x<=a+.011 and y>=b-.011 for x,y in quiet)):
            raise ValueError('Unverified audio outside retake timeline')
    return gaps


def check_scoped_quiet(quiet,duration,timeline):
    """Prove all inter-turn material quiet; >1s is assessed per clip instead."""
    if not math.isfinite(duration) or duration<=0 or not timeline or timeline[-1]['end_s']>duration+.01:
        raise ValueError('Timeline exceeds recording')
    previous=0.0
    for a,b in quiet:
        if not (math.isfinite(a) and math.isfinite(b) and 0<=a<b<=duration+.011 and a>=previous):raise ValueError('Invalid quiet intervals')
        previous=b
    gaps=[(0.0,timeline[0]['start_s'])]+[(a['end_s'],b['start_s']) for a,b in zip(timeline,timeline[1:])]+[(timeline[-1]['end_s'],duration)]
    for a,b in gaps:
        if (b<a and not same_pcm_frame_boundary(a,b)) or (b-a>.01 and not any(x<=a+.011 and y>=b-.011 for x,y in quiet)):
            raise ValueError('Unverified audio outside retake timeline')
    return gaps


def scoped_clip_quiet(quiet,duration):
    return (duration>.2 and not any(b-a>1 for a,b in quiet) and
            any(a<=.001 and b>=.1 for a,b in quiet) and
            any(a<=duration-.1 and b>=duration-.011 for a,b in quiet))


def check_task(work,task_id,batch,episode_sha,manifest):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,100}',str(task_id)):
        raise ValueError('Unsafe task ID')
    if (work/'tasks').is_symlink() or (work/'tasks'/task_id).is_symlink() or (work/'order.json').is_symlink():
        raise ValueError('Unsafe task ledger')
    order=read(work/'order.json');fleet_module=prepare.binding_builder.fleet
    fleet_module.validate_order(order)
    rows=[x for x in order['tasks'] if x.get('id')==task_id]
    if (len(rows)!=1 or rows[0].get('kind')!='retake' or rows[0].get('reviewKind')!='lesson-turn-retake' or
        Path(rows[0]['batchFolder']).resolve()!=batch.resolve() or rows[0]['episodeSha256']!=episode_sha):
        raise ValueError('Not the marked lesson-retake Fleet task')
    td=work/'tasks'/task_id; expected=(td/'materialized.json').resolve()
    if manifest.resolve()!=expected or not expected.is_file():raise ValueError('Wrong task materialization')
    if any((td/n).is_symlink() or not (td/n).is_file() for n in ('receipt.local.json','materialization.local.json','original.mp3','report.json')):
        raise ValueError('Unsafe task evidence')
    receipt=read(td/'receipt.local.json'); servers={s['id']:s for s in order['servers']}
    server=servers.get(receipt.get('server'));job=receipt.get('job_id')
    if (not server or receipt.get('base')!=server['base'] or receipt.get('digest')!=episode_sha or
        not isinstance(job,str) or not re.fullmatch(r'[A-Za-z0-9_-]+',job) or not receipt.get('job_token')):
        raise ValueError('Foreign receipt')
    m=read(manifest);intent=read(td/'materialization.local.json')
    if intent!={**m,'base':receipt['base'],'job_id':job}:raise ValueError('Materialization intent mismatch')
    for name,key in (('original.mp3','audioSha256'),('report.json','reportSha256')):
        if digest(td/name)!=m.get(key) or digest(batch/name)!=m.get(key):raise ValueError('Materialized file mismatch')
    return td


def check_limits():
    line=next(x for x in Path('/proc/self/cgroup').read_text().splitlines() if x.startswith('0::'))
    folder=Path('/sys/fs/cgroup')/line[3:].lstrip('/')
    mem=(folder/'memory.max').read_text().strip();quota,period=(folder/'cpu.max').read_text().split()
    if mem=='max' or int(mem)>4*1024**3 or quota=='max' or int(quota)/int(period)>1.5:
        raise ValueError('4 GiB / 150% CPU cgroup required')


def retake_order_evidence(work,pins,task_id):
    """Bind a current order or a strict historical append-only snapshot."""
    names=('retakeOrderSnapshotPath','retakeReceiptSnapshotPath','retakeReceiptSnapshotSha256')
    present=[name in pins for name in names]
    translated={'orderSha256':pins.get('retakeOrderSha256')}
    if any(present):
        if not all(present):raise ValueError('Incomplete retake order snapshot pins')
        for key in names[:2]:
            value=pins[key]
            if not isinstance(value,str) or not Path(value).is_absolute() or not Path(value).resolve().is_relative_to(PRIVATE):
                raise ValueError('Retake snapshot must be private')
        translated.update(orderSnapshotPath=pins[names[0]],receiptSnapshotPath=pins[names[1]],receiptSnapshotSha256=pins[names[2]])
    try:
        prepare.binding_builder.validate_order_snapshot(work,translated)
    except ValueError as exc:
        if str(exc) != 'Formerly absent receipt changed' or task_id != 'lesson-retake-computer-001':
            raise
        bridge=load('computer_snapshot_reconciliation','reconcile-computer-retake-snapshot.py')
        bridge.verify(work,pins,task_id,prepare.binding_builder.validate_order_snapshot)
    if any(present):
        snapshot=Path(pins[names[0]]);receipts=Path(pins[names[1]])
        old=read(snapshot);record=read(receipts)
        if task_id not in {x['id'] for x in old['tasks']} or record['receipts'].get(task_id)!=pins.get('retakeReceiptSha256'):
            raise ValueError('Retake task or receipt absent from historical snapshot')
        return {'retakeOrderSha256':snapshot,'retakeReceiptSnapshotSha256':receipts}
    return {'retakeOrderSha256':Path(work)/'order.json'}


def verify_retake(args):
    """Reconstruct and verify the complete source-bound Fleet retake inputs.

    Does not verify a previously generated ASR proof, nor confer approval.
    Callers must independently protect against input changes while using the
    returned objects and must validate ASR, audio, and model evidence.
    """
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,100}',args.retake_task_id):raise ValueError('Unsafe retake task ID')
    paths=[args.original_batch,args.original_binding,args.original_segment,args.retake_selection,args.source_fleet_work,
           args.source_pins,args.source_selection,args.retake_batch,args.retake_fleet_work,args.retake_manifest,args.retake_pins,args.model_baseline]
    if any(not p.is_absolute() or p.is_symlink() or not p.exists() or not p.resolve().is_relative_to(PRIVATE) for p in paths):
        raise ValueError('Inputs must exist in private production storage')
    for p in (args.original_binding,args.original_segment,args.retake_selection,args.source_pins,args.source_selection,args.retake_manifest,args.retake_pins,args.model_baseline):
        if not p.is_file() or p.stat().st_mode&0o077 or p.parent.stat().st_mode&0o077:raise ValueError('Input evidence must be private')
    if not re.fullmatch(r'[0-9a-f]{64}',args.retake_pins_sha256) or digest(args.retake_pins)!=args.retake_pins_sha256:
        raise ValueError('Retake pin file changed')
    pins=read(args.retake_pins)
    inputs={'episodeSha256':args.retake_batch/'episode.json','mappingSha256':args.retake_batch/'mapping.json',
            'provenanceSha256':args.retake_batch/'provenance.json','audioSha256':args.retake_batch/'original.mp3',
            'reportSha256':args.retake_batch/'report.json','materializedSha256':args.retake_manifest,
            'retakeReceiptSha256':args.retake_fleet_work/'tasks'/args.retake_task_id/'receipt.local.json',
            'retakeIntentSha256':args.retake_fleet_work/'tasks'/args.retake_task_id/'materialization.local.json'}
    inputs.update(retake_order_evidence(args.retake_fleet_work,pins,args.retake_task_id))
    if digest(args.retake_pins)!=args.retake_pins_sha256:raise ValueError('Retake pins changed')
    for key,path in inputs.items():
        if path.is_symlink() or not path.is_file() or not re.fullmatch(r'[0-9a-f]{64}',str(pins.get(key,''))) or digest(path)!=pins[key]:
            raise ValueError('Retake input hash mismatch: '+key)
    td=check_task(args.retake_fleet_work,args.retake_task_id,args.retake_batch,pins['episodeSha256'],args.retake_manifest)
    episode,mapping,provenance=(read(inputs[k]) for k in ('episodeSha256','mappingSha256','provenanceSha256'))
    expected_ep,expected_map,expected_prov=prepare.build(args.original_batch,args.original_binding,args.original_segment,args.retake_selection,
        args.source_fleet_work,args.source_task_id,args.source_pins,args.source_selection)
    if (episode!=expected_ep or mapping!=expected_map or provenance!={**expected_prov,'episodeSha256':pins['episodeSha256'],'mappingSha256':pins['mappingSha256']} or
            provenance.get('reviewKind')!='lesson-turn-retake' or provenance.get('adoptionAllowed') is not False):
        raise ValueError('Retake preparation cannot be reconstructed')
    timeline=validate_timeline(episode,mapping,read(inputs['reportSha256']))
    if digest(args.retake_pins)!=args.retake_pins_sha256 or any(digest(path)!=pins[key] for key,path in inputs.items()):
        raise ValueError('Retake inputs changed during reconstruction')
    if retake_order_evidence(args.retake_fleet_work,pins,args.retake_task_id)!={k:v for k,v in inputs.items() if k in ('retakeOrderSha256','retakeReceiptSnapshotSha256')}:
        raise ValueError('Retake order evidence changed')
    return episode,mapping,provenance,timeline,td,inputs


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('original-batch','original-binding','original-segment','retake-selection','source-fleet-work',
                 'source-pins','source-selection','retake-batch','retake-fleet-work','retake-manifest',
                 'retake-pins','model-baseline'):
        parser.add_argument('--'+name,type=Path,required=True)
    for name in ('source-task-id','retake-task-id','retake-pins-sha256','model-baseline-sha256'):
        parser.add_argument('--'+name,required=True)
    parser.add_argument('--selective',action='store_true')
    parser.add_argument('--resume',action='store_true',help='Resume input/model/helper-bound per-turn evidence')
    args=parser.parse_args();check_limits();os.umask(0o077)
    os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',OMP_NUM_THREADS='2',OPENBLAS_NUM_THREADS='2',MKL_NUM_THREADS='2')
    with open(PRIVATE/'.fleet-retake-review.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        episode,mapping,provenance,timeline,td,inputs=verify_retake(args)
        timeline,timeline_resolution=review.audio_timeline.resolve(episode,read(inputs['reportSha256']),len(fleet.samples(inputs['audioSha256'])))
        live.verify_model_baseline(args.model_baseline,args.model_baseline_sha256)
        # Snapshot-backed order evidence is already in inputs. Rehashing the
        # live full order would falsely stale unchanged source ASR whenever an
        # unrelated legitimate task is appended. Direct-order legacy pins still
        # include the actual order in inputs and remain exact.
        task_files=[td/'receipt.local.json',td/'materialization.local.json']
        before={str(p):digest(p) for p in [*inputs.values(),*task_files,args.retake_pins,args.model_baseline]}
        key,identity=cache.fingerprint([*inputs.values(),*task_files,args.retake_pins,args.model_baseline],(WHISPER,PARAKEET),{'selective':args.selective})
        from faster_whisper import WhisperModel
        whisper=para=None
        whole=fleet.samples(inputs['audioSha256']);duration=len(whole)/16000
        quiet=fleet.cleanup.quiet_intervals(whole,minimum=.01)
        gaps=(check_scoped_quiet if args.selective else check_quiet)(quiet,duration,timeline)
        parent=args.retake_batch/'private-lesson-retake-reviews';parent.mkdir(mode=0o700,exist_ok=True)
        output=cache.directory(parent,key,identity,args.resume);rows=[]
        for item in timeline:
            turn=item['turn'];clip=output/f'turn-{turn:04d}.wav'
            cached=cache.turn(output,turn,key)
            if cached is not None:
                if cached.get('turn')!=turn or cached.get('text')!=item['text']:raise ValueError('Cached retake identity differs')
                rows.append(cached);continue
            if whisper is None:
                whisper=WhisperModel(str(WHISPER),device='cpu',compute_type='int8',cpu_threads=2,local_files_only=True)
                para=fleet.asr.build_model(PARAKEET,2)
            fleet.command(['ffmpeg','-nostdin','-v','error','-threads','1','-ss',str(item['start_s']),'-t',str(item['end_s']-item['start_s']),'-i',str(inputs['audioSha256']),'-ar','16000','-ac','1','-c:a','pcm_s16le','-y',str(clip)])
            a,b,d,windows=fleet.recognize(whisper,para,clip);samples=fleet.samples(clip)
            q=fleet.cleanup.quiet_intervals(samples,minimum=.01)
            passed=(abs(len(samples)/16000-(item['end_s']-item['start_s']))<=.05 and abs(d-len(samples)/16000)<=.05 and
                    exact(item['text'],a,d) and exact(item['text'],b,d) and not any(y-x>1 for x,y in q))
            if args.selective:passed=passed and scoped_clip_quiet(q,len(samples)/16000)
            selected=next(m for m in mapping if m['firstTurn']<=turn<m['endTurn'])
            row={'turn':turn,'sourceLessonId':selected['sourceLessonId'],'sourceTurn':selected['sourceTurn'],'text':item['text'],
                 'sourceClipSha256':selected['sourceClipSha256'],'sourceBindingSha256':selected['sourceBindingSha256'],
                 'segmentReviewSha256':selected['segmentReviewSha256'],'editorialRevision':selected['editorialRevision'],
                 'clipSha256':digest(clip),'sourceStart':item['start_s'],'sourceEnd':item['end_s'],'duration':d,
                 'whisperWords':a,'parakeetWords':b,'parakeetWindows':windows,'quietIntervals':q,'audioEdits':[],
                 'diagnosticPassed':bool(passed),'releaseApproved':False,'humanListeningReview':False}
            cache.immutable(output/f'turn-{turn:04d}-proof.json',row);cache.save_turn(output,turn,key,row);rows.append(row)
            if args.resume:
                print(json.dumps({'progress':'turn-reviewed','turn':turn,'completed':len(rows),'total':len(timeline),
                                  'passed':row['diagnosticPassed'],'output':str(output)}),flush=True)
        verify_retake(args);live.verify_model_baseline(args.model_baseline,args.model_baseline_sha256)
        if before!={str(p):digest(p) for p in [*inputs.values(),*task_files,args.retake_pins,args.model_baseline]}:
            raise ValueError('Retake inputs changed during review')
        if (key,identity)!=cache.fingerprint([*inputs.values(),*task_files,args.retake_pins,args.model_baseline],(WHISPER,PARAKEET),{'selective':args.selective}):
            raise ValueError('Inputs, helpers or models changed during review')
        summary={'schema':'new-lesson-turn-retake-selective-review-v1' if args.selective else 'new-lesson-turn-retake-review-v1','reviewKind':'lesson-turn-retake','sourceLessonId':provenance['lessonId'],
                 'sourceBindingSha256':provenance['sourceBindingSha256'],'sourceSegmentReviewSha256':provenance['segmentReviewSha256'],
                 'retakeInputSha256':{k:digest(v) for k,v in inputs.items()},'retakePinsSha256':args.retake_pins_sha256,
                 'modelBaselineSha256':args.model_baseline_sha256,'wholeDuration':duration,'wholeQuietIntervals':quiet,'timelineGaps':gaps,
                 'turnProofs':[{'turn':x['turn'],'sourceTurn':x['sourceTurn'],'proofSha256':digest(output/f'turn-{x["turn"]:04d}-proof.json'),
                                'clipSha256':x['clipSha256'],'diagnosticPassed':x['diagnosticPassed']} for x in rows],
                 'diagnosticPassed':all(x['diagnosticPassed'] for x in rows),'releaseApproved':False,'adoptionAllowed':False,
                 'reviewFingerprint':key,'parakeetWindowingAlgorithm':fleet.asr.WINDOWING_ALGORITHM,
                 'timelineResolution':timeline_resolution,
                 'humanListeningReview':False,'limitations':'ASR and quiet thresholds are imperfect; no full lesson assembly, content approval or human listening.'}
        cache.immutable(output/'results.json',summary)
        print(json.dumps({'output':str(output),'diagnosticPassed':summary['diagnosticPassed'],'adoptionAllowed':False}),flush=True)


if __name__=='__main__':main()
