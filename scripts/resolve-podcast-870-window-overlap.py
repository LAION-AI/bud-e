"""One pinned 870 window-overlap decision; no general ASR deduplication.

Only two identical words from the second overlapping window are excluded from
the derived transcript. Both original windows remain in immutable raw evidence.
Estimated emission times are not proof of exact acoustic boundaries; no hearing.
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
splice=load('window870_splice','resolve-podcast-870-reassembly.py')
base=splice.base;r=base.r
SOURCE=base.BATCH/'private-reviews/scoped-870-reassembly-myrslprz'
PROOF=SOURCE/'raw-proof.json'
PROOF_SHA='524f89e14d162ca2dd01f7594d767722cf92422e9a326720004efda591e9bff7'
AUDIO=SOURCE/'assembly-0.wav'
AUDIO_SHA='d1997c63bcf785abd5990f7d083af50563e87eec459af00bc5604978c060bdb3'
PARTS=['42f376b024a4e28b2856743bc79581475879b3c28029f19bfd145b6aa39b699f',
       'f1c1458283da5985cf0c1d6e6b731d303e4b8fa6d28bee86fe133a4d2bf8907b',
       'b1dec9eb083dcedecad21964b031d41e0f1d4b8bf1b37cb3a7aa1fd161a959b8',
       'bf7bb13745e8114c664b6519901c64d5cf06c5409d5432bb800cf41924231e9b',
       '0372f1c1add1dc52aaa45861a733e4ea59df5e986beb4783a04a71c34cf4b337']


def scoped_merge(windows, expected_words):
    if not isinstance(windows,list) or len(windows)!=2 or [x.get('offsetSeconds') for x in windows]!=[0,27]:
        raise ValueError('Unexpected ASR windows')
    groups=[r.cleanup.parakeet_words({'windows':[w]}) for w in windows]
    if groups[0]+groups[1]!=expected_words or len(groups[0])<2 or len(groups[1])!=2:
        raise ValueError('Unexpected word reconstruction')
    def token(w):return w['word'].strip('.,!?').casefold()
    if [token(w) for w in groups[0][-2:]]!=['einzelheiten','kennen'] or [token(w) for w in groups[1]]!=['einzelheiten','kennen']:
        raise ValueError('Only the two exact duplicate words may be merged')
    for left,right in zip(groups[0][-2:],groups[1]):
        if not (left['start']<right['end'] and right['start']<left['end'] and
                left['lastTokenStart']<=28 and right['start']>=27 and right['lastTokenStart']<=28):
            raise ValueError('Words do not overlap in the shared window')
    derived=[dict(w) for w in windows]
    derived[1]=dict(derived[1],tokens=[],timestamps=[],logprobs=[],text='')
    if r.cleanup.parakeet_words({'windows':derived})!=groups[0]:raise ValueError('Unexpected derived window words')
    return groups[0],derived


def main():
    base.limits();os.umask(0o077)
    with open(base.ROOT/'.fleet-retake-review.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if r.digest(PROOF)!=PROOF_SHA or r.digest(AUDIO)!=AUDIO_SHA:raise ValueError('Source proof/audio changed')
        inventory,episode,mapping,report,selected=base.verify_inputs()
        alternate=splice.verify_alternate(inventory,episode['turns'][4]['text'])
        proof=r.read(PROOF)
        expected_pins={str(k):v for k,v in {**base.PINS,**splice.ALT_PINS}.items()}
        if proof.get('sourcePins')!=expected_pins or len(proof.get('parts',[]))!=5 or len(proof.get('attempts',[]))!=3:
            raise ValueError('Unexpected source or attempt proof')
        attempt=proof['attempts'][0]
        if attempt['sha256']!=AUDIO_SHA or attempt['path']!=str(AUDIO) or attempt['gapSeconds']!=0:
            raise ValueError('Not the approved 0-second assembly')
        with tempfile.TemporaryDirectory(prefix='verify-870-windows-',dir=SOURCE) as tmp:
            parts=[];timelines={t['turn']:t for t in report['timeline']}
            for n,part in enumerate(proof['parts']):
                t=alternate if n==4 else timelines[n];batch=splice.ALT if n==4 else base.BATCH
                source=splice.ALT_REVIEW/'00870/raw-0007.wav' if n==4 else base.REVIEW/f'00870/raw-{n:04d}.wav'
                if (part['turn']!=n or part['sourceTurn']!=t['turn'] or part['text']!=t['text'] or
                    part['rawSha256']!=r.digest(source) or part['sha256']!=PARTS[n] or
                    not base.exact(t['text'],base.normalized(part['whisperWords']))):
                    raise ValueError('Part source or Whisper differs')
                if n==0:
                    padded=part.get('padded',{})
                    if padded.get('gapSeconds')!=.08 or not splice.first_turn_exception(t['text'],padded.get('words',[])):
                        raise ValueError('Isolated exception differs')
                elif not base.exact(t['text'],base.normalized(part['parakeetWords'])):
                    raise ValueError('Part Parakeet differs')
                raw=Path(tmp)/f'raw-{n}.wav'
                r.command(['ffmpeg','-nostdin','-v','error','-threads','1','-ss',str(t['start_s']),'-t',str(t['end_s']-t['start_s']),'-i',str(batch/'original.mp3'),'-ar','16000','-ac','1','-c:a','pcm_s16le',str(raw)])
                if r.digest(raw)!=part['rawSha256'] or r.cleanup.quiet_intervals(r.samples(raw))!=part['quietIntervals']:
                    raise ValueError('Source slice or quiet changed')
                target=Path(tmp)/f'part-{n}.wav'
                r.renderer.render_clip({'source':str(batch/'original.mp3'),'sourceOffset':t['start_s'],'duration':len(r.samples(raw))/16000},
                                       {'keepRanges':part['keepRanges'],'fades':part['fades']},target)
                if r.digest(target)!=PARTS[n]:raise ValueError('Part render differs')
                parts.append(target)
            recreated=Path(tmp)/'assembly.wav';splice.repair.assemble(parts,0,recreated)
            if r.digest(recreated)!=AUDIO_SHA:raise ValueError('Not the original montage')
        words,derived=scoped_merge(attempt['parakeetWindows'],attempt['parakeetWords'])
        text=selected[0]['replacementText']
        if (not base.exact(text,base.normalized(attempt['whisperWords'])) or
            not base.exact(text,base.normalized(words)) or
            r.cleanup.quiet_intervals(r.samples(AUDIO))!=attempt['quietIntervals'] or
            any(y-x>1 for x,y in attempt['quietIntervals'])):
            raise ValueError('Full ASR, protected content, tail or quiet mismatch')
        base.verify_inputs();splice.verify_alternate(inventory,episode['turns'][4]['text'])
        if r.digest(PROOF)!=PROOF_SHA or r.digest(AUDIO)!=AUDIO_SHA:raise ValueError('Evidence changed')
        out=Path(tempfile.mkdtemp(prefix='scoped-870-window-',dir=base.BATCH/'private-reviews'))
        raw={'originalProofSha256':PROOF_SHA,'sourcePins':proof['sourcePins'],'originalAttempt':attempt,'parts':proof['parts'],
             'excludedSecondWindowWords':['Einzelheiten','kennen.'],'note':'Only the two overlapping-window tokens are excluded from the derived ASR; emission/ends are estimated. No human listening.', 'humanListeningReview':False}
        r.save(out/'raw-proof.json',raw)
        row=r.read(base.REVIEW/'00870/result.json')
        row={**row,'passed':True,'reasons':[],'path':str(AUDIO),'sha256':AUDIO_SHA,'duration':attempt['duration'],
             'words':base.normalized(attempt['whisperWords']), 'asrProof':{'whisperModel':'Systran/faster-whisper-small',
             'whisperRevision':'536b0662742c02347bc0e980a01041f333bce120','language':'de','whisperWords':attempt['whisperWords'],
             'parakeetWords':words,'parakeetWindows':derived,'parakeetRevision':r.asr.MODEL_REVISION,'parts':proof['parts']},
             'scopedEditorialDecision':{'originalReviewSha256':base.PINS[base.REVIEW/'results.json'],'audioSha256':AUDIO_SHA,
             'rawProofSha256':r.digest(out/'raw-proof.json'),'basis':'Only isolated Parakeet heißt omission and Berta/Bertha spelling; exactly two duplicate words removed from the second overlapping ASR window. Both complete derived transcripts and source clips checked; timestamps estimated.',
             'humanListeningReview':False,'audibilityNotVerified':True}}
        r.save(out/'scoped-results.json',{'sourceSha256':base.PINS[base.BATCH/'original.mp3'],'results':[row]})
        print(json.dumps({'output':str(out/'scoped-results.json'),'passed':True,'humanListeningReview':False}),flush=True)


if __name__=='__main__':main()
