"""Pinned 1104 review: one isolated Parakeet inflection, strict full montage.

Three fixed gaps, no other text exception, no adoption or publication.
The nine-word spelling is a documented editorial compromise, not pronunciation.
"""
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import tempfile

HERE=Path(__file__).resolve().parent
def load(name,filename):
    spec=importlib.util.spec_from_file_location(name,HERE/filename)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod
base=load('reassembly1104_base','resolve-podcast-870-padding.py')
r=base.r;repair=load('reassembly1104_repair','repair-fleet-assembly.py')
BATCH=base.ROOT/'fleet-de-20261115/batches/retake-dendriten-letters-06'
REVIEW=BATCH/'private-reviews/review-u1ug_sn2'
MANIFEST=base.ROOT/'fleet-de-20261115/tasks/retake-dendriten-letters-06/materialized.json'
IDENTITY='2be05e159df751a138eac017561f4fe8d65f281b77ab000756dd0a18befe1788'
PINS={
 base.INV:'03f7ddc52f9ef7bd7762e22d9dde78474f6bca23737f3e205114aa8c5f23a7c7',
 MANIFEST:'dda4d9827fef72e5e1ffebde0915434869fbf9a7945834781d9986604fb4ccea',
 BATCH/'episode.json':'4ec9d00b195ad5ba2c6e3e66d9bd600ee73cc5775cbb1f9c682693d60173eec3',
 BATCH/'mapping.json':'0c3dcc40b37a1ff97803b1a5023d9c58ca1b8a8a01e820383b614d87da7ed9c5',
 BATCH/'original.mp3':'4eed05cda0a192a04e17c9bd5fd7c259706539a465172f2b01fc9d920f6bb43f',
 BATCH/'report.json':'4de00c9e791e7dc19b3afead65152f6ff7a40fb07843d42fb733ad9d7932db0f',
 REVIEW/'results.json':'70003cc08bb97d2d07aca2684770e6a37fdd990b9ae48bff38c491fec620ee74',
 REVIEW/'01104/result.json':'98eb16babb0c15c00cb2627871bc4a2c84ac17332f225e25fd7f85728bedf654',
 REVIEW/'01104/turn-0000-audit.json':'092ed81d39984d76ed3b9ec8bd2a15facfe12ff711ce664a99b94dc2791221ea',
 REVIEW/'01104/turn-0001-audit.json':'edf45b703c4fa49d9b3a90ad2fc87e44583d9700f1bfaadbdb26a2dbc056f583',
 REVIEW/'01104/turn-0002-audit.json':'8dc3e85bd9b4c7fa4acf8f7a65f9d9e24b963c5a87ec641e24875f9046cb78d5',
 REVIEW/'01104/turn-0003-audit.json':'473fb689d90e5e7399f1c0ebde46f834051939a96096fe4f82431838c8f33ec8',
 REVIEW/'01104/turn-0004-audit.json':'db2628b7f1bbd41d59ecdde640365135c9ca6cc759cc876ae54e1301a766fa74',
 REVIEW/'01104/raw-0000.wav':'2b5d647522258d25219f2fa8987573c4d081924b7aa8b317ec27aed73188f2dd',
 REVIEW/'01104/raw-0001.wav':'1e56ae270f6eb345908f7fb03c37a1bac06a48c8ccdbb0c1cc31e0ca54a0dc6a',
 REVIEW/'01104/raw-0002.wav':'5e9699bc7d2c4ee5b6c82442c9caed2d6b30817127c4a78c686cbac048033c59',
 REVIEW/'01104/raw-0003.wav':'ff957a2cb160a9995b66de2158a08e4ef2d7a0d7a212da45066706de3e1b9933',
 REVIEW/'01104/raw-0004.wav':'5f9529302c551e46d7459da70e8730c1d6fcc6ad049671b618911fd2f10ad233',
}


def normalized_isolated(words):
    output=[dict(w) for w in words];tokens=[w['word'].strip('.,!?').casefold() for w in output]
    hits=[i for i,w in enumerate(tokens) if w=='rechnungen']
    if len(hits)!=1:raise ValueError('Exactly one Rechnungen required')
    i=hits[0]
    if tokens[max(0,i-2):i+3]!=['als','die','rechnungen','unseres','lernmodells']:
        raise ValueError('Inflection outside exact context')
    output[i]['word']=output[i]['word'].replace('Rechnungen','Rechnung')
    return output


def verify_inputs():
    for path,sha in PINS.items():
        if r.digest(path)!=sha:raise ValueError('Pinned source changed')
    inventory=r.read(base.INV);episode,mapping,report=(r.read(BATCH/n) for n in ('episode.json','mapping.json','report.json'))
    r.validate_batch(episode,mapping,report,inventory);r.check_source_hashes(BATCH/'original.mp3',BATCH/'report.json',r.read(MANIFEST))
    selected=[x for x in mapping if x['originalInventoryIndex']==1104]
    rows=[x for x in r.read(REVIEW/'results.json')['results'] if x['originalInventoryIndex']==1104]
    if (len(selected)!=1 or len(rows)!=1 or rows[0]!=r.read(REVIEW/'01104/result.json') or rows[0]['originalIdentity']!=IDENTITY or
        rows[0]['editorialRevision']!=selected[0].get('editorialRevision') or rows[0]['reasons']!=['turn 4: independent ASR mismatch'] or
        list(range(selected[0]['firstTurn'],selected[0]['endTurn']))!=[0,1,2,3,4]):raise ValueError('Unexpected mapping/review')
    timeline={t['turn']:t for t in report['timeline']}
    for n in range(5):
        a=r.read(REVIEW/f'01104/turn-{n:04d}-audit.json');t=timeline[n]
        if (a['text']!=t['text'] or a['sourceStart']!=t['start_s'] or a['sourceEnd']!=t['end_s'] or
            a['sourceSha256']!=PINS[BATCH/'original.mp3'] or a['reportSha256']!=PINS[BATCH/'report.json'] or
            a['rawSha256']!=PINS[REVIEW/f'01104/raw-{n:04d}.wav'] or not base.exact(a['text'],a['whisperWords'])):
            raise ValueError('Original Whisper or source mismatch')
        words=normalized_isolated(a['parakeetWords']) if n==4 else a['parakeetWords']
        if not base.exact(a['text'],words):raise ValueError('Original Parakeet mismatch')
    return inventory,episode,mapping,report,selected


def main():
    base.limits();os.umask(0o077);os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',OMP_NUM_THREADS='2',OPENBLAS_NUM_THREADS='2',MKL_NUM_THREADS='2')
    if not (base.MODEL/'encoder-model.int8.onnx').is_file() or not (r.WHISPER_SMALL/'model.bin').is_file():raise ValueError('Local ASR models required')
    with open(base.ROOT/'.fleet-retake-review.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        inventory,episode,mapping,report,selected=verify_inputs()
        out=Path(tempfile.mkdtemp(prefix='scoped-1104-reassembly-',dir=BATCH/'private-reviews'))
        from faster_whisper import WhisperModel
        whisper=WhisperModel(str(r.WHISPER_SMALL),device='cpu',compute_type='int8',cpu_threads=2,local_files_only=True)
        para=r.asr.build_model(base.MODEL,2);timeline={x['turn']:x for x in report['timeline']};parts=[];raw=[]
        for turn in range(5):
            t=timeline[turn];source=REVIEW/f'01104/raw-{turn:04d}.wav';recreated=out/f'raw-{turn:04d}.wav'
            r.command(['ffmpeg','-nostdin','-v','error','-threads','1','-ss',str(t['start_s']),'-t',str(t['end_s']-t['start_s']),'-i',str(BATCH/'original.mp3'),'-ar','16000','-ac','1','-c:a','pcm_s16le',str(recreated)])
            if r.digest(recreated)!=PINS[source]:raise ValueError('Source extraction mismatch')
            a,b,duration,windows=r.recognize(whisper,para,recreated)
            record={'turn':turn,'text':t['text'],'rawSha256':r.digest(recreated),'whisperWords':a,'parakeetWords':b,'parakeetWindows':windows}
            try:bcheck=normalized_isolated(b) if turn==4 and not base.exact(t['text'],b) else b
            except ValueError:bcheck=b
            if not base.exact(t['text'],a) or not base.exact(t['text'],bcheck):
                raw.append(record);r.save(out/'raw-proof.json',{'passed':False,'parts':raw});print(json.dumps({'output':str(out),'passed':False,'reason':'isolated ASR mismatch'}));return
            record['isolatedParakeetInflectionExcepted']=turn==4 and bcheck is not b
            quiet=r.cleanup.quiet_intervals(r.samples(recreated))
            if turn==4:
                ranges=[[0,7.70],[8.20,8.65]]
                fades=[{'in':0,'out':.10},{'in':.10,'out':.10}]
                if (not any(x<=7.60 and y>=7.70 for x,y in quiet) or
                    not any(x<=8.20 and y>=8.30 for x,y in quiet) or
                    not any(x<=8.55 and y>=8.65 for x,y in quiet)):
                    raise ValueError('Requested fades are not wholly in measured quiet')
                for words in (a,b):
                    for word in words:
                        if not any(word['start']>=start+fade['in'] and word['end']<=end-fade['out']
                                   for (start,end),fade in zip(ranges,fades)):
                            raise ValueError('ASR word overlaps removed audio or fade')
                edits=[{'kind':'measured-quiet-removal','from':7.70,'to':8.20},
                       {'kind':'measured-quiet-trailing-removal','from':8.65,'to':duration},
                       {'kind':'retain-unidentified-energy','from':8.30,'to':8.46}]
            else:
                ranges,edits,empty=r.cleanup.keep_ranges(duration,quiet)
                r.shorten_boundary_quiet(ranges,edits,quiet);fades,problems=r.cleanup.fade_windows(ranges,quiet,duration)
                if empty or problems or len(ranges)!=1 or ranges[0][0]!=0 or a[-1]['end']>ranges[-1][1]-fades[-1]['out']:
                    raise ValueError('Unsafe clip range or fade')
            part=out/f'part-{turn:04d}.wav'
            r.renderer.render_clip({'source':str(BATCH/'original.mp3'),'sourceOffset':t['start_s'],'duration':duration},{'keepRanges':ranges,'fades':fades},part)
            record.update({'quietIntervals':quiet,'keepRanges':ranges,'fades':fades,'edits':edits,'sha256':r.digest(part)})
            raw.append(record);parts.append(part)
        attempts=[]
        for n,gap in enumerate((0.0,.08,.3)):
            target=out/f'assembly-{n}.wav';repair.assemble(parts,gap,target)
            a,b,duration,windows=r.recognize(whisper,para,target);quiet=r.cleanup.quiet_intervals(r.samples(target));text=selected[0]['replacementText']
            valid=base.exact(text,a) and base.exact(text,b) and not any(y-x>1 for x,y in quiet)
            attempts.append({'gapSeconds':gap,'path':str(target),'sha256':r.digest(target),'duration':duration,'whisperWords':a,'parakeetWords':b,'parakeetWindows':windows,'quietIntervals':quiet,'passed':bool(valid)})
        verify_inputs();proof={'sourcePins':{str(k):v for k,v in PINS.items()},'parts':raw,'attempts':attempts,'humanListeningReview':False}
        r.save(out/'raw-proof.json',proof);passed=[a for a in attempts if a['passed']]
        if not passed:print(json.dumps({'output':str(out),'passed':False,'reason':'No full dual-ASR montage passed'}),flush=True);return
        chosen=passed[0];source=r.read(REVIEW/'01104/result.json')
        row={**source,'passed':True,'reasons':[],'path':chosen['path'],'sha256':chosen['sha256'],'duration':chosen['duration'],'words':chosen['whisperWords'],
             'asrProof':{'whisperModel':'Systran/faster-whisper-small','whisperRevision':'536b0662742c02347bc0e980a01041f333bce120','language':'de',
             'whisperWords':chosen['whisperWords'],'parakeetWords':chosen['parakeetWords'],'parakeetWindows':chosen['parakeetWindows'],
             'parakeetRevision':r.asr.MODEL_REVISION,'parts':raw},
             'scopedEditorialDecision':{'originalReviewSha256':PINS[REVIEW/'results.json'],'audioSha256':chosen['sha256'],
             'rawProofSha256':r.digest(out/'raw-proof.json'),'humanListeningReview':False,
             'basis':'Only isolated turn 4 Parakeet Rechnungen/Rechnung is excepted; both models fully recognized the selected montage exactly, including Rechnung and all nine codewords. All raw ASR retained.'}}
        r.save(out/'scoped-results.json',{'sourceSha256':PINS[BATCH/'original.mp3'],'results':[row]})
        print(json.dumps({'output':str(out/'scoped-results.json'),'passed':True,'gapSeconds':chosen['gapSeconds'],'humanListeningReview':False}),flush=True)


if __name__=='__main__':main()
