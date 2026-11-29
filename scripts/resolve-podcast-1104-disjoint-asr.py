"""Re-recognize one pinned 1104 montage in two disjoint quiet-boundary pieces.

No word, number, negation, tail, spelling or window-merge waiver. The original
PCM is covered exactly once, and the complete montage gets fresh Whisper ASR.
Private evidence only; no adoption, publication or human-listening claim.
"""
import fcntl
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import tempfile
import wave

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('d1104_base',HERE/'resolve-podcast-1104-reassembly.py')
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
r=base.r
SOURCE=base.BATCH/'private-reviews/scoped-1104-reassembly-e9etpymp'
PROOF=SOURCE/'raw-proof.json';PROOF_SHA='02cc59efe85ea1658e01d0a6dc00c1393471d3cad45dfceac616b5ba4ad203dd'
AUDIO=SOURCE/'assembly-0.wav';AUDIO_SHA='1425a972340e41db19594be7dd0a1ed5e1286eacab46a747433caa01210dcb2e'
PARTS=['f59348812d04efb7e6a36798547a22f3db3ccb35171f09cbb0e86a335c53deeb',
       'defa7cece56bbbc911f15b4b4b86f04dfe710fec378363cab0e4e68f96691f00',
       '0b04c81e2a195bf23b3f32197cb19e49a58190626da95976cdd0da93ffa9aad5',
       'f61f6fdc774a8c244cf1bfbc8f623527fcbadab64c80aedff6ac055afb32b2e1',
       'cd7bcdba821af6b0cc5a42e72ce231981ce7621f8491eca8065c7dce21144592']
MODEL_PINS={
 r.WHISPER_SMALL/'model.bin':'3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671',
 r.WHISPER_SMALL/'config.json':'b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828',
 r.WHISPER_SMALL/'tokenizer.json':'fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab',
 r.WHISPER_SMALL/'vocabulary.txt':'34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913',
 base.base.MODEL/'config.json':'666903c76b9798caf2c210afd4f6cd60b08a8dbf9800ec8d7a3bc0d2148ac466',
 base.base.MODEL/'decoder_joint-model.int8.onnx':'eea7483ee3d1a30375daedc8ed83e3960c91b098812127a0d99d1c8977667a70',
 base.base.MODEL/'encoder-model.int8.onnx':'6139d2fa7e1b086097b277c7149725edbab89cc7c7ae64b23c741be4055aff09',
 base.base.MODEL/'nemo128.onnx':'a9fde1486ebfcc08f328d75ad4610c67835fea58c73ba57e3209a6f6cf019e9f',
 base.base.MODEL/'vocab.txt':'d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d'}


def sha(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def verify_pins():
    if sha(PROOF)!=PROOF_SHA or sha(AUDIO)!=AUDIO_SHA:raise ValueError('Pinned montage or proof changed')
    for path,expected in MODEL_PINS.items():
        if sha(path)!=expected:raise ValueError('Local ASR model hash differs')
    return base.verify_inputs()


def read_pcm(path):
    with wave.open(str(path),'rb') as w:
        if (w.getnchannels(),w.getsampwidth(),w.getframerate(),w.getcomptype())!=(1,2,48000,'NONE'):
            raise ValueError('Unexpected PCM format')
        return w.readframes(w.getnframes())


def split_pcm(pcm,frame):
    if len(pcm)%2 or type(frame) is not int or not 0<frame<len(pcm)//2:
        raise ValueError('Invalid PCM split')
    return pcm[:frame*2],pcm[frame*2:]


def write_pcm(path,data):
    with wave.open(str(path),'wb') as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(48000);w.writeframes(data)
    os.chmod(path,0o600)


def main():
    base.base.limits();os.umask(0o077)
    os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',OMP_NUM_THREADS='2',OPENBLAS_NUM_THREADS='2',MKL_NUM_THREADS='2')
    with open(base.base.ROOT/'.fleet-retake-review.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        inventory,episode,mapping,report,selected=verify_pins()
        proof=r.read(PROOF);attempt=proof['attempts'][0]
        if (proof.get('sourcePins')!={str(k):v for k,v in base.PINS.items()} or len(proof.get('parts',[]))!=5 or
            attempt.get('sha256')!=AUDIO_SHA or attempt.get('gapSeconds')!=0 or attempt.get('path')!=str(AUDIO)):
            raise ValueError('Unexpected source proof')
        audio_pcm=read_pcm(AUDIO);all_parts=[]
        for n,expected in enumerate(PARTS):
            path=SOURCE/f'part-{n:04d}.wav';record=proof['parts'][n]
            if sha(path)!=expected or record['sha256']!=expected or record['turn']!=n:
                raise ValueError('Source part changed')
            all_parts.append(read_pcm(path))
        if b''.join(all_parts)!=audio_pcm:raise ValueError('Full PCM does not equal pinned part concatenation')
        split_frame=len(all_parts[0])//2;seam=split_frame/48000;duration=len(audio_pcm)/96000
        quiet=r.cleanup.quiet_intervals(r.samples(AUDIO))
        if quiet!=attempt['quietIntervals'] or not any(a+.1<=seam<=b-.1 for a,b in quiet):
            raise ValueError('Part boundary is not safely within measured silence')
        if seam>=28 or duration-seam>=28 or any(b-a>1 for a,b in quiet):
            raise ValueError('Invalid segment duration or excessive quiet')
        first,second=split_pcm(audio_pcm,split_frame)
        if first+second!=audio_pcm:raise ValueError('PCM coverage changed')
        out=Path(tempfile.mkdtemp(prefix='scoped-1104-disjoint-',dir=base.BATCH/'private-reviews'))
        files=[out/'segment-0.wav',out/'segment-1.wav']
        for p,data in zip(files,(first,second)):write_pcm(p,data)
        if read_pcm(files[0])+read_pcm(files[1])!=audio_pcm:raise ValueError('WAV roundtrip changed PCM')
        from faster_whisper import WhisperModel
        whisper=WhisperModel(str(r.WHISPER_SMALL),device='cpu',compute_type='int8',cpu_threads=2,local_files_only=True)
        para=r.asr.build_model(base.base.MODEL,2)
        w=r.review.transcribe(whisper,AUDIO);text=selected[0]['replacementText']
        segments=[];full_windows=[];words=[]
        for i,(path,offset) in enumerate(zip(files,(0,seam))):
            d,windows=r.asr.recognize(para,path)
            if len(windows)!=1 or windows[0].get('offsetSeconds')!=0 or d>=28:raise ValueError('Unexpected Parakeet internal windows')
            local=r.cleanup.parakeet_words({'windows':windows})
            expected=episode['turns'][0]['text'] if i==0 else ' '.join(episode['turns'][n]['text'] for n in range(1,5))
            good=base.base.exact(expected,local)
            segments.append({'path':str(path),'sha256':sha(path),'offsetSeconds':offset,'duration':d,'windows':windows,'words':local,'passed':good})
            full_windows.extend([{**window,'offsetSeconds':offset} for window in windows])
            words.extend([{**word,'start':word['start']+offset,'end':word['end']+offset,
                           **({'lastTokenStart':word['lastTokenStart']+offset} if 'lastTokenStart' in word else {})} for word in local])
        reconstructed=r.cleanup.parakeet_words({'windows':full_windows})
        if len(words)!=len(reconstructed):raise ValueError('Parakeet offset word count differs')
        for left,right in zip(words,reconstructed):
            if (left['word']!=right['word'] or any(not math.isclose(left[k],right[k],rel_tol=0,abs_tol=1e-9)
                    for k in ('start','end','lastTokenStart'))):
                raise ValueError('Parakeet offset reconstruction differs')
        words=reconstructed
        passed=(all(x['passed'] for x in segments) and base.base.exact(text,w) and base.base.exact(text,words))
        verify_pins()
        result={'passed':bool(passed),'sourceProofSha256':PROOF_SHA,'audioSha256':AUDIO_SHA,
                'partsSha256':PARTS,'models':{str(k):v for k,v in MODEL_PINS.items()},
                'seamFrame':split_frame,'sampleRate':48000,'seamSeconds':seam,'duration':duration,
                'quietIntervals':quiet,'segments':segments,'whisperWords':w,'parakeetWords':words,
                'parakeetWindows':full_windows,'humanListeningReview':False,
                'limitations':['ASR is not human listening; prior isolated Parakeet mismatch retained in source proof',
                               'Technical word-name spelling does not teach the pronunciation Dendriten']}
        r.save(out/'raw-proof.json',result)
        if not passed:
            print(json.dumps({'output':str(out),'passed':False,'reason':'disjoint or whole-ASR mismatch'}),flush=True);return
        source=r.read(base.REVIEW/'01104/result.json')
        row={**source,'passed':True,'reasons':[],'path':str(AUDIO),'sha256':AUDIO_SHA,'duration':duration,'words':w,
             'asrProof':{'whisperModel':'Systran/faster-whisper-small','whisperRevision':'536b0662742c02347bc0e980a01041f333bce120',
             'language':'de','whisperWords':w,'parakeetWords':words,'parakeetWindows':full_windows,
             'parakeetRevision':r.asr.MODEL_REVISION,'parts':proof['parts']},
             'scopedEditorialDecision':{'originalReviewSha256':base.PINS[base.REVIEW/'results.json'],
             'audioSha256':AUDIO_SHA,'rawProofSha256':r.digest(out/'raw-proof.json'),
             'basis':'Fresh strict Whisper on complete montage and Parakeet on two PCM-exact disjoint segments covering all audio; no word or window waiver.',
             'humanListeningReview':False}}
        r.save(out/'scoped-results.json',{'sourceSha256':base.PINS[base.BATCH/'original.mp3'],'results':[row]})
        print(json.dumps({'output':str(out/'scoped-results.json'),'passed':True,'humanListeningReview':False}),flush=True)


if __name__=='__main__':main()
