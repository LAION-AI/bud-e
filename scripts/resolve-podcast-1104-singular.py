"""One pinned 1104 inflection decision; no audio edit, adoption or listening."""
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import tempfile

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('singular1104_source',HERE/'resolve-podcast-1104-disjoint-asr.py')
d=importlib.util.module_from_spec(spec);spec.loader.exec_module(d)
r=d.r;base=d.base
SOURCE=base.BATCH/'private-reviews/scoped-1104-disjoint-5xicechs'
PROOF=SOURCE/'raw-proof.json';PROOF_SHA='b95e4c3078b7d98a7a66ae0a5c5d8a25456ba35c6eee20a3a6dc6576cfaf9112'
SEGMENTS=[SOURCE/'segment-0.wav',SOURCE/'segment-1.wav']
SEGMENT_SHAS=['77da1d0869a4444c4e9289d4d3c0f5409ecb3bdb9748c4e0794710246ae85f8e',
              '2ebd312321b367c55614aa3199d8b1135f2ef8a0a4174013f06227134f7ba018']


def normalized(windows):
    if not isinstance(windows,list) or len(windows)!=2 or [x.get('offsetSeconds') for x in windows]!=[0,4.71]:
        raise ValueError('Unexpected disjoint windows')
    result=[dict(w) for w in windows];second=dict(result[1]);tokens=list(second['tokens'])
    pattern=[' als',' die',' Re','ch','n','ungen',' unser','es',' L','ern','mod','ell','s']
    hits=[i for i in range(len(tokens)-len(pattern)+1) if tokens[i:i+len(pattern)]==pattern]
    if len(hits)!=1:raise ValueError('Expected exactly one pinned subtoken context')
    i=hits[0]+5
    if second['text'].count('Rechnungen unseres Lernmodells')!=1:
        raise ValueError('Unexpected full-window text')
    tokens[i]='ung';second['tokens']=tokens
    second['text']=second['text'].replace('Rechnungen unseres Lernmodells','Rechnung unseres Lernmodells',1)
    logprobs=list(second['logprobs']);logprobs[i]=None;second['logprobs']=logprobs
    result[1]=second
    return result


def main():
    base.base.limits();os.umask(0o077)
    with open(base.base.ROOT/'.fleet-retake-review.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if d.sha(PROOF)!=PROOF_SHA or any(d.sha(p)!=s for p,s in zip(SEGMENTS,SEGMENT_SHAS)):
            raise ValueError('Pinned disjoint proof or segment changed')
        inventory,episode,mapping,report,selected=d.verify_pins()
        data=r.read(PROOF)
        if (data.get('passed') is not False or data.get('audioSha256')!=d.AUDIO_SHA or
            data.get('sourceProofSha256')!=d.PROOF_SHA or data.get('partsSha256')!=d.PARTS or
            data.get('models')!={str(k):v for k,v in d.MODEL_PINS.items()} or
            data.get('seamFrame')!=226080 or data.get('sampleRate')!=48000 or data.get('seamSeconds')!=4.71 or
            len(data.get('segments',[]))!=2 or [s.get('sha256') for s in data['segments']]!=SEGMENT_SHAS):
            raise ValueError('Unexpected disjoint proof')
        audio=d.read_pcm(d.AUDIO);split=d.split_pcm(audio,data['seamFrame'])
        if [d.read_pcm(p) for p in SEGMENTS]!=list(split):raise ValueError('Segments do not exactly cover audio')
        quiet=r.cleanup.quiet_intervals(r.samples(d.AUDIO))
        if quiet!=data['quietIntervals'] or not any(a+.1<=4.71<=b-.1 for a,b in quiet) or any(b-a>1 for a,b in quiet):
            raise ValueError('Quiet boundary or pause invalid')
        windows=data['parakeetWindows'];raw=r.cleanup.parakeet_words({'windows':windows})
        if raw!=data['parakeetWords'] or not base.base.exact(episode['turns'][0]['text'],data['segments'][0]['words']):
            raise ValueError('Parakeet raw window reconstruction differs')
        derived=normalized(windows);corrected=r.cleanup.parakeet_words({'windows':derived})
        if len(raw)!=len(corrected):raise ValueError('Number of words changed')
        changed=[]
        for i,(before,after) in enumerate(zip(raw,corrected)):
            if before!=after:
                if {**before,'word':'Rechnung'}!=after or before['word']!='Rechnungen':
                    raise ValueError('Unexpected word or timestamp change')
                changed.append(i)
        if len(changed)!=1:raise ValueError('Exactly one inflection change required')
        text=selected[0]['replacementText']
        if not base.base.exact(text,data['whisperWords']) or not base.base.exact(text,corrected):
            raise ValueError('Complete transcript, numerals, negation or tail differs')
        d.verify_pins()
        if d.sha(PROOF)!=PROOF_SHA or any(d.sha(p)!=s for p,s in zip(SEGMENTS,SEGMENT_SHAS)):
            raise ValueError('Evidence changed during decision')
        out=Path(tempfile.mkdtemp(prefix='scoped-1104-singular-',dir=base.BATCH/'private-reviews'))
        evidence={'originalProofSha256':PROOF_SHA,'sourceProofSha256':d.PROOF_SHA,'audioSha256':d.AUDIO_SHA,
                  'segmentSha256':SEGMENT_SHAS,'modelSha256':data['models'],'seamFrame':data['seamFrame'],
                  'rawWhisperWords':data['whisperWords'],'rawParakeetWords':raw,'rawParakeetWindows':windows,
                  'derivedParakeetWindows':derived,'changedWordIndex':changed[0],
                  'coordinatorId':'/root/terra_full_corpus_manager',
                  'authorId':'/root/terra_full_corpus_manager/new_lesson_review',
                  'reviewerId':'/root/terra_full_corpus_manager/revision_qa',
                  'technicalReviewerId':'/root/terra_full_corpus_manager/new_lesson_review',
                  'editorialReviewerId':'/root/terra_full_corpus_manager/revision_qa',
                  'reviewLimitation':'Independent editorial QA relied on the coordinator’s described findings; it did not independently recompute audio or hashes. IDs are team labels, not authenticated human identities.',
                  'humanListeningReview':False}
        r.save(out/'raw-proof.json',evidence)
        source=r.read(base.REVIEW/'01104/result.json')
        row={**source,'passed':True,'reasons':[],'path':str(d.AUDIO),'sha256':d.AUDIO_SHA,'duration':data['duration'],
             'words':data['whisperWords'],'asrProof':{'whisperModel':'Systran/faster-whisper-small',
             'whisperRevision':'536b0662742c02347bc0e980a01041f333bce120','language':'de','whisperWords':data['whisperWords'],
             'parakeetWords':corrected,'parakeetWindows':derived,'parakeetRevision':r.asr.MODEL_REVISION,
             'parts':r.read(d.PROOF)['parts']},
             'scopedEditorialDecision':{'originalReviewSha256':base.PINS[base.REVIEW/'results.json'],
             'audioSha256':d.AUDIO_SHA,'rawProofSha256':r.digest(out/'raw-proof.json'),
             'basis':'Only the exact Rechnungen→Rechnung local inflection in disjoint Parakeet ASR. Whisper full audio is exact; raw ASR and PCM proofs are preserved.',
             'humanListeningReview':False,'audibilityNotVerified':True}}
        r.save(out/'scoped-results.json',{'sourceSha256':base.PINS[base.BATCH/'original.mp3'],'results':[row]})
        print(json.dumps({'output':str(out/'scoped-results.json'),'passed':True,'humanListeningReview':False}),flush=True)


if __name__=='__main__':main()
