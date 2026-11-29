"""Pinned 870 re-review: bounded silence padding, never waive missing words.

Uses only the existing source. Two Parakeet padding probes at most; if neither
recognizes the entire first turn, stop. Only Berta/Bertha spelling is scoped.
No adoption, publication or human listening claim.
"""
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import tempfile

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('review870_padding',HERE/'review-fleet-podcasts.py')
r=importlib.util.module_from_spec(spec);spec.loader.exec_module(r)
ROOT=Path('/mnt/md3/spirit/bude-podcast-production')
BATCH=ROOT/'fleet-de-20261115/batches/retake-polymorphie-06'
REVIEW=BATCH/'private-reviews/review-vth5imaf'
INV=ROOT/'audio-cleanup-20261115/inventory-before-fleet-adoption.json'
MANIFEST=ROOT/'fleet-de-20261115/tasks/retake-polymorphie-06/materialized.json'
MODEL=ROOT/'audio-cleanup-20261115/parakeet-int8'
PINS={
 INV:'03f7ddc52f9ef7bd7762e22d9dde78474f6bca23737f3e205114aa8c5f23a7c7',
 MANIFEST:'1d9d8187b07ab797148af3e424d3d7d43148926b33fcaa5ab4d0c560e25edf65',
 BATCH/'episode.json':'2ea731a2222751a6554a8913b40eb2074481916041e25cdf8cdf3ee4d59a4902',
 BATCH/'mapping.json':'cd90580058d931ec879ad629e936ba30e0d87216c7eabf42a31249bedd67b64e',
 BATCH/'original.mp3':'ab16074db8fa29fabbc20c6659f12ece4a0c9e9ae969d7c35b21aa81a73482d6',
 BATCH/'report.json':'803d965e4d40b222b7844026ed2ed9674eeeebb1c7d5d3b9fa1cc51874cc9951',
 REVIEW/'results.json':'cb98f7ccc33a120f73878d8b9887b286cbd594df307fe52db653ebef6f928cee',
 REVIEW/'00870/result.json':'04597b26ab3072d15da252c882038a8c1287b937b8543b28f064959acd89e552',
 REVIEW/'00870/turn-0000-audit.json':'89c76f8850c986bd6e27688f3158be7e48e50c7467be196537c52a6a253a3e9d',
 REVIEW/'00870/turn-0001-audit.json':'5162fdbb5389c552222efb36d43dfd267532f9e4177244f5a5aaff53ebef45d9',
 REVIEW/'00870/turn-0002-audit.json':'39c0d85a7c5a711f68dda42b25ea2f247ee063547feefe9fd0d87ad8a40fdc43',
 REVIEW/'00870/turn-0003-audit.json':'5b2b0e71824c265b86532eeb55aec4d07947c1f4ec6bc466b362d62ca68c2fb0',
 REVIEW/'00870/turn-0004-audit.json':'2addca7fea373ba73c9244f6052f6c7f931cabaf5fbd6d0c58f4cee3da3a92de',
 REVIEW/'00870/raw-0000.wav':'6da8bfa897b9ea00edf6d7ed4edf3688c10dfca1a0011c01d7e74dd9dc745f32',
 REVIEW/'00870/raw-0001.wav':'f065cccc5702b641313029e254ab8689ead29026594208ef8d5b81b95b6fe35e',
 REVIEW/'00870/raw-0002.wav':'1b906407ded174152013d10bc306f7fdb3938d83305216f2fc272b8b3ec52bf8',
 REVIEW/'00870/raw-0003.wav':'5813fd9b6ff25a616de35276838d5959dccd7ec56b8d53ef23f156bad24c20d1',
 REVIEW/'00870/raw-0004.wav':'6491de4e6a2ef4386995d77d6fc9b5a343b02f7772147d51195d5b6b2ebc59a4',
}
IDENTITY='7aa7a2554c746668a1e71c90ffd50af9174ee0a5d13961c9c8c40f272eb72051'


def normalized(words):
    result=[dict(w) for w in words]; tokens=[w['word'].strip('.,!?').casefold() for w in result]
    hits=[i for i,w in enumerate(tokens) if w=='bertha']
    if len(hits)>1: raise ValueError('Unexpected repeated name')
    if hits:
        i=hits[0]
        if tokens[max(0,i-4):i+1]!=['von','gustav','ida','und','bertha']:
            raise ValueError('Name is outside exact spelling context')
        result[i]['word']=result[i]['word'].replace('Bertha','Berta')
    return result


def exact(text,words):
    c=r.cleanup.transcript_check(text,words)
    return bool(r.strict_match(text,words) and c['anchor'] and c['anchor']['index']==len(words)-1)


def verify_inputs():
    for path,sha in PINS.items():
        if r.digest(path)!=sha: raise ValueError('Pinned input changed')
    inventory=r.read(INV);episode,mapping,report=(r.read(BATCH/n) for n in ('episode.json','mapping.json','report.json'))
    r.validate_batch(episode,mapping,report,inventory);r.check_source_hashes(BATCH/'original.mp3',BATCH/'report.json',r.read(MANIFEST))
    selected=[m for m in mapping if m['originalInventoryIndex']==870]
    rows=[x for x in r.read(REVIEW/'results.json')['results'] if x['originalInventoryIndex']==870]
    if (len(selected)!=1 or len(rows)!=1 or rows[0]!=r.read(REVIEW/'00870/result.json') or
        rows[0]['originalIdentity']!=IDENTITY or rows[0]['editorialRevision']!=selected[0].get('editorialRevision') or
        rows[0]['reasons']!=['turn 0: independent ASR mismatch','turn 1: independent ASR mismatch'] or
        list(range(selected[0]['firstTurn'],selected[0]['endTurn']))!=[0,1,2,3,4]):
        raise ValueError('Unexpected mapping or review')
    timeline={t['turn']:t for t in report['timeline']}
    for n in range(5):
        a=r.read(REVIEW/f'00870/turn-{n:04d}-audit.json');t=timeline[n]
        if (a['text']!=t['text'] or a['sourceStart']!=t['start_s'] or a['sourceEnd']!=t['end_s'] or
            a['sourceSha256']!=PINS[BATCH/'original.mp3'] or a['reportSha256']!=PINS[BATCH/'report.json'] or
            a['rawSha256']!=PINS[REVIEW/f'00870/raw-{n:04d}.wav'] or not exact(a['text'],normalized(a['whisperWords']))):
            raise ValueError('Source audit mismatch')
        if n and not exact(a['text'],normalized(a['parakeetWords'])): raise ValueError('Other source turn mismatch')
    return inventory,episode,mapping,report,selected


def limits():
    line=next(x for x in Path('/proc/self/cgroup').read_text().splitlines() if x.startswith('0::'))
    folder=Path('/sys/fs/cgroup')/line[3:].lstrip('/')
    mem=(folder/'memory.max').read_text().strip();q,p=(folder/'cpu.max').read_text().split()
    if mem=='max' or int(mem)>4*1024**3 or q=='max' or int(q)/int(p)>1.5: raise ValueError('4 GiB / 150% cgroup required')


def padded(para,source,gap,out):
    r.command(['ffmpeg','-nostdin','-v','error','-threads','1','-i',str(source),'-af',f'adelay={int(gap*1000)}:all=1,apad=pad_dur={gap}', '-ar','16000','-ac','1','-c:a','pcm_s16le',str(out)])
    duration,windows=r.asr.recognize(para,out)
    return duration,windows,r.cleanup.parakeet_words({'windows':windows})


def main():
    limits();os.umask(0o077);os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',OMP_NUM_THREADS='2',OPENBLAS_NUM_THREADS='2',MKL_NUM_THREADS='2')
    if not (MODEL/'encoder-model.int8.onnx').is_file() or not (r.WHISPER_SMALL/'model.bin').is_file(): raise ValueError('Local models required')
    with open(ROOT/'.fleet-retake-review.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        inventory,episode,mapping,report,selected=verify_inputs()
        out=Path(tempfile.mkdtemp(prefix='scoped-870-padding-',dir=BATCH/'private-reviews'))
        para=r.asr.build_model(MODEL,2);probes=[];choice=None
        for gap in (.08,.30):
            audio=out/f'probe-{int(gap*100):02}.wav'
            duration,windows,words=padded(para,REVIEW/'00870/raw-0000.wav',gap,audio)
            passed=exact(episode['turns'][0]['text'],words)
            probes.append({'gapSeconds':gap,'path':str(audio),'sha256':r.digest(audio),'windows':windows,'words':words,'passed':passed})
            if passed: choice=gap;break
        r.save(out/'probes.json',{'sourceSha256':PINS[REVIEW/'00870/raw-0000.wav'],'probes':probes})
        if choice is None:
            print(json.dumps({'output':str(out),'passed':False,'reason':'Neither padding probe passed exact first turn'}),flush=True);return
        from faster_whisper import WhisperModel
        whisper=WhisperModel(str(r.WHISPER_SMALL),device='cpu',compute_type='int8',cpu_threads=2,local_files_only=True)
        orig_read,orig_validate,orig_recognize=r.read,r.validate_batch,r.recognize
        raw=[]
        def read(path): return selected if Path(path)==BATCH/'mapping.json' else orig_read(path)
        def validate(ep,mp,rp,inv):
            if mp!=selected: raise ValueError('Unexpected mapping')
            orig_validate(ep,mapping,rp,inv)
        def recognize(w,p,path):
            a,b,duration,windows=orig_recognize(w,p,path);name=Path(path).name
            record={'path':str(path),'sha256':r.digest(path),'whisperWords':a,'parakeetWords':b,'parakeetWindows':windows}
            if name.startswith('raw-'):
                n=int(name[4:8]);text=episode['turns'][n]['text']
                if r.digest(path)!=PINS[REVIEW/f'00870/raw-{n:04d}.wav']: raise ValueError('Re-extracted source differs')
                if n==0:
                    extra=out/'fresh-padded-00.wav';_,pwindows,pwords=padded(p,path,choice,extra)
                    record['padded']={'gap':choice,'sha256':r.digest(extra),'words':pwords,'windows':pwindows}
                    if not exact(text,pwords): raw.append(record);raise ValueError('Fresh padded Parakeet mismatch')
                    b=[]
                    for word in pwords:
                        w2=dict(word)
                        for key in ('start','end','lastTokenStart'):
                            if key in w2: w2[key]-=choice
                        if w2['start']<0 or w2['end']>duration+.01: raise ValueError('Padded word outside original clip')
                        b.append(w2)
                    windows=pwindows
            elif name=='retake.wav':text=selected[0]['replacementText']
            else:raise ValueError('Unexpected audio')
            raw.append(record);a2,b2=normalized(a),normalized(b)
            if not exact(text,a2) or not exact(text,b2):raise ValueError('Fresh dual-ASR mismatch or tail')
            return a2,b2,duration,windows
        r.read,r.validate_batch,r.recognize=read,validate,recognize
        try:results=r.process(BATCH,inventory,r.read(MANIFEST),whisper,para,out)
        except ValueError:
            r.save(out/'raw-recognitions.json',{'records':raw,'passed':False})
            print(json.dumps({'output':str(out),'passed':False,'reason':'Fresh recognition or tail mismatch'}),flush=True);return
        rawfile=out/'raw-recognitions.json';r.save(rawfile,{'records':raw,'passed':len(results)==1 and results[0]['passed']})
        verify_inputs()
        if len(results)!=1 or not results[0]['passed']:
            print(json.dumps({'output':str(out),'passed':False}),flush=True);return
        row=results[0];row['scopedEditorialDecision']={'originalReviewSha256':PINS[REVIEW/'results.json'],'audioSha256':row['sha256'],
            'rawRecognitionsSha256':r.digest(rawfile),'probeSha256':r.digest(out/'probes.json'),'paddingSeconds':choice,
            'basis':'Parakeet first turn independently recognized with bounded silent padding, no missing-word waiver; only Bertha/Berta spelling normalized. Both recognizers rechecked all other words, tails and final montage.', 'humanListeningReview':False}
        r.save(out/'scoped-results.json',{'sourceSha256':PINS[BATCH/'original.mp3'],'results':[row]})
        print(json.dumps({'output':str(out/'scoped-results.json'),'passed':True,'humanListeningReview':False}),flush=True)


if __name__=='__main__':main()
