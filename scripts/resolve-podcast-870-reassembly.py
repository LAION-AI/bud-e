"""Pinned 870 exception: isolated Parakeet omission, never whole-audio omission.

Only the exact first-turn isolated omission of 'heißt' is allowed, and only if
both independent recognizers recognize the complete assembled speech. Exactly
three fixed assembly paddings are checked. No adoption, publication or listening.
"""
import fcntl
import argparse
import importlib.util
import json
import os
from pathlib import Path
import tempfile

HERE=Path(__file__).resolve().parent
def load(name,filename):
    spec=importlib.util.spec_from_file_location(name,HERE/filename)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod
base=load('reassembly870_base','resolve-podcast-870-padding.py')
r=base.r
repair=load('reassembly870_repair','repair-fleet-assembly.py')
ALT=base.ROOT/'fleet-de-20261115/batches/retake-technical-corrected-02'
ALT_REVIEW=ALT/'private-reviews/review-d84nrtqd'
ALT_MANIFEST=base.ROOT/'fleet-de-20261115/tasks/retake-technical-corrected-02/materialized.json'
ALT_PINS={
 ALT/'episode.json':'69500ea8f141fb163beef8dbc1709d33c486e84ba881d2eb9374515bfb3cf795',
 ALT/'mapping.json':'13536e0dff5d3c6b1ee1326a95e2a9bb54554e079205cb358373751bdbc260e4',
 ALT/'original.mp3':'f0c0af51286e0685896b7e2309ea642eaf35f50da92e3f9338274138bc65fbce',
 ALT/'report.json':'a5c937367c3a0f38e4b415d4d2d363119eb6dd901a9d0c8cbd15e098d6226ba3',
 ALT_MANIFEST:'8c4fa0f11e43b78d0bf9d4f4377d8b00aa3ed23d435e67881cd25f12f3b899a2',
 ALT_REVIEW/'results.json':'95e4b8818b15e6151df99da74ce43ccf413a74f46a56de2b832f6b0998dbe0bd',
 ALT_REVIEW/'00870/result.json':'0ca5bab64cdbc5025444a84c0b15f2f872cc7c5567ea7932c9a6fcd1f4e161fb',
 ALT_REVIEW/'00870/turn-0007-audit.json':'32721a354858aeef052f571fee1eb3b1331dd907f48166cefedaecf787b54a28',
 ALT_REVIEW/'00870/raw-0007.wav':'5ccdca49dbb3886f7062f3f6d46f5ee53bb599daf99be4eac76f6a2855238d07',
}


def verify_alternate(inventory, expected):
    for path,sha in ALT_PINS.items():
        if r.digest(path)!=sha:raise ValueError('Alternate source changed')
    ep,mp,report=(r.read(ALT/n) for n in ('episode.json','mapping.json','report.json'))
    r.validate_batch(ep,mp,report,inventory);r.check_source_hashes(ALT/'original.mp3',ALT/'report.json',r.read(ALT_MANIFEST))
    chosen=[m for m in mp if m['originalInventoryIndex']==870]
    rows=[x for x in r.read(ALT_REVIEW/'results.json')['results'] if x['originalInventoryIndex']==870]
    audit=r.read(ALT_REVIEW/'00870/turn-0007-audit.json')
    timeline=[x for x in report['timeline'] if x['turn']==7]
    if (len(chosen)!=1 or len(rows)!=1 or rows[0]!=r.read(ALT_REVIEW/'00870/result.json') or
        rows[0]['originalIdentity']!=base.IDENTITY or not chosen[0]['firstTurn']<=7<chosen[0]['endTurn'] or
        len(timeline)!=1 or audit['text']!=expected or timeline[0]['text']!=expected or
        audit['sourceStart']!=timeline[0]['start_s'] or audit['sourceEnd']!=timeline[0]['end_s'] or
        audit['sourceSha256']!=ALT_PINS[ALT/'original.mp3'] or audit['reportSha256']!=ALT_PINS[ALT/'report.json'] or
        audit['rawSha256']!=ALT_PINS[ALT_REVIEW/'00870/raw-0007.wav'] or
        not base.exact(expected,audit['whisperWords']) or not base.exact(expected,audit['parakeetWords'])):
        raise ValueError('Alternate source or dual-ASR mismatch')
    return timeline[0]


def first_turn_exception(text,words):
    if text.count('heißt')!=1: return False
    return base.exact(text.replace('heißt ','',1),words)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--alternate-last',action='store_true')
    args=parser.parse_args()
    base.limits();os.umask(0o077)
    os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',OMP_NUM_THREADS='2',OPENBLAS_NUM_THREADS='2',MKL_NUM_THREADS='2')
    if not (base.MODEL/'encoder-model.int8.onnx').is_file() or not (r.WHISPER_SMALL/'model.bin').is_file():raise ValueError('Local ASR models required')
    with open(base.ROOT/'.fleet-retake-review.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        inventory,episode,mapping,report,selected=base.verify_inputs()
        alternate=verify_alternate(inventory,episode['turns'][4]['text']) if args.alternate_last else None
        out=Path(tempfile.mkdtemp(prefix='scoped-870-reassembly-',dir=base.BATCH/'private-reviews'))
        from faster_whisper import WhisperModel
        whisper=WhisperModel(str(r.WHISPER_SMALL),device='cpu',compute_type='int8',cpu_threads=2,local_files_only=True)
        para=r.asr.build_model(base.MODEL,2)
        timeline={x['turn']:x for x in report['timeline']}; parts=[]; raw=[]
        for turn in range(5):
            t=alternate if turn==4 and alternate else timeline[turn]
            batch=ALT if turn==4 and alternate else base.BATCH
            source=ALT_REVIEW/'00870/raw-0007.wav' if turn==4 and alternate else base.REVIEW/f'00870/raw-{turn:04d}.wav'
            source_pins=ALT_PINS if turn==4 and alternate else base.PINS
            recreated=out/f'raw-{turn:04d}.wav'
            r.command(['ffmpeg','-nostdin','-v','error','-threads','1','-ss',str(t['start_s']),'-t',str(t['end_s']-t['start_s']),'-i',str(batch/'original.mp3'),'-ar','16000','-ac','1','-c:a','pcm_s16le',str(recreated)])
            if r.digest(recreated)!=source_pins[source]:raise ValueError('Source extraction mismatch')
            a,b,duration,windows=r.recognize(whisper,para,recreated)
            record={'turn':turn,'sourceTurn':t['turn'],'sourceSha256':source_pins[batch/'original.mp3'],'reportSha256':source_pins[batch/'report.json'],'text':t['text'],'rawSha256':r.digest(recreated),'whisperWords':a,'parakeetWords':b,'parakeetWindows':windows}
            a2,b2=base.normalized(a),base.normalized(b)
            if not base.exact(t['text'],a2):
                raw.append(record);r.save(out/'raw-proof.json',{'passed':False,'parts':raw});print(json.dumps({'output':str(out),'passed':False,'reason':'isolated Whisper mismatch'}));return
            if turn==0:
                padded_file=out/'first-padded-008.wav';_,pwindows,pwords=base.padded(para,recreated,.08,padded_file)
                record['padded']={'gapSeconds':.08,'sha256':r.digest(padded_file),'words':pwords,'windows':pwindows}
                if not base.exact(t['text'],pwords) and not first_turn_exception(t['text'],pwords):
                    raw.append(record);r.save(out/'raw-proof.json',{'passed':False,'parts':raw});print(json.dumps({'output':str(out),'passed':False,'reason':'first turn has additional Parakeet mismatch'}));return
                record['isolatedParakeetHeisstOmitted']=not base.exact(t['text'],pwords)
            elif not base.exact(t['text'],b2):
                raw.append(record);r.save(out/'raw-proof.json',{'passed':False,'parts':raw});print(json.dumps({'output':str(out),'passed':False,'reason':'isolated Parakeet mismatch'}));return
            quiet=r.cleanup.quiet_intervals(r.samples(recreated))
            ranges,edits,empty=r.cleanup.keep_ranges(duration,quiet)
            r.shorten_boundary_quiet(ranges,edits,quiet)
            fades,problems=r.cleanup.fade_windows(ranges,quiet,duration)
            if empty or problems or len(ranges)!=1 or ranges[0][0]!=0 or a[-1]['end']>ranges[-1][1]-fades[-1]['out']:
                raise ValueError('Unsafe clip range or fade')
            part=out/f'part-{turn:04d}.wav'
            r.renderer.render_clip({'source':str(batch/'original.mp3'),'sourceOffset':t['start_s'],'duration':duration}, {'keepRanges':ranges,'fades':fades},part)
            record.update({'quietIntervals':quiet,'keepRanges':ranges,'fades':fades,'edits':edits,'sha256':r.digest(part)})
            raw.append(record);parts.append(part)
        attempts=[]
        for n,gap in enumerate((0.0,.08,.3)):
            target=out/f'assembly-{n}.wav';repair.assemble(parts,gap,target)
            a,b,duration,windows=r.recognize(whisper,para,target)
            quiet=r.cleanup.quiet_intervals(r.samples(target));text=selected[0]['replacementText']
            valid=base.exact(text,base.normalized(a)) and base.exact(text,base.normalized(b)) and not any(y-x>1 for x,y in quiet)
            attempts.append({'gapSeconds':gap,'path':str(target),'sha256':r.digest(target),'duration':duration,'whisperWords':a,'parakeetWords':b,'parakeetWindows':windows,'quietIntervals':quiet,'passed':bool(valid)})
        base.verify_inputs()
        if alternate:verify_alternate(inventory,episode['turns'][4]['text'])
        proof={'sourcePins':{str(k):v for k,v in {**base.PINS,**(ALT_PINS if alternate else {})}.items()},'parts':raw,'attempts':attempts,'humanListeningReview':False}
        r.save(out/'raw-proof.json',proof)
        passed=[a for a in attempts if a['passed']]
        if not passed:
            print(json.dumps({'output':str(out),'passed':False,'reason':'No full dual-ASR montage passed'}),flush=True);return
        chosen=passed[0];source=r.read(base.REVIEW/'00870/result.json')
        row={**source,'passed':True,'reasons':[],'path':chosen['path'],'sha256':chosen['sha256'],'duration':chosen['duration'],
             'words':base.normalized(chosen['whisperWords']),'asrProof':{'whisperModel':'Systran/faster-whisper-small',
             'whisperRevision':'536b0662742c02347bc0e980a01041f333bce120','language':'de','whisperWords':chosen['whisperWords'],
             'parakeetWords':chosen['parakeetWords'],'parakeetWindows':chosen['parakeetWindows'],'parakeetRevision':r.asr.MODEL_REVISION,'parts':raw},
             'scopedEditorialDecision':{'originalReviewSha256':base.PINS[base.REVIEW/'results.json'],'audioSha256':chosen['sha256'],
             'rawProofSha256':r.digest(out/'raw-proof.json'),'humanListeningReview':False,
             'basis':'Only first isolated Parakeet omission of heißt is excepted; both models fully recognized the selected montage including heißt. Only Berta/Bertha spelling normalized. All raw ASR retained.'}}
        r.save(out/'scoped-results.json',{'sourceSha256':base.PINS[base.BATCH/'original.mp3'],'results':[row]})
        print(json.dumps({'output':str(out/'scoped-results.json'),'passed':True,'gapSeconds':chosen['gapSeconds'],'humanListeningReview':False}),flush=True)


if __name__=='__main__':main()
