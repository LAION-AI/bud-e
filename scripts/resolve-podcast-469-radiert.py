"""Resolve one pinned 469 assembly transcript; no adoption or publication.

Whisper's single contextual radiert/addiert disagreement is scoped to one
exact assembly. Both original clips and the complete Parakeet transcript must
match without a waiver. This does not assert human listening or audibility.
"""
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent
def load(name, filename):
    spec=importlib.util.spec_from_file_location(name, HERE/filename)
    obj=importlib.util.module_from_spec(spec); spec.loader.exec_module(obj); return obj
r=load('resolve469_fleet','review-fleet-podcasts.py')
repair=load('resolve469_repair','repair-fleet-assembly.py')
ROOT=Path('/mnt/md3/spirit/bude-podcast-production')
BATCH=ROOT/'fleet-de-20261115/batches/retake-three-clear-04'
REVIEW=BATCH/'private-reviews/review-mif7smo3'
REPAIR=REVIEW/'assembly-repairs/repair-tlkw9aqm'
INV=ROOT/'audio-cleanup-20261115/inventory-before-fleet-adoption.json'
MANIFEST=ROOT/'fleet-de-20261115/tasks/retake-three-clear-04/materialized.json'
IDENTITY='67f4c5436f20769c51fabc0249ebb5de4ffba10ba57efba3e930f879c78c96dc'
PINS={
 INV:'03f7ddc52f9ef7bd7762e22d9dde78474f6bca23737f3e205114aa8c5f23a7c7',
 MANIFEST:'845f7045279ed2baa9c4ff474ef004b45955f27aa9ba0afce2527ffb4e0c664f',
 BATCH/'episode.json':'f98171d7d552b9fc4cacdbbeebdd945ce497102c96bed8180ba97cfc224fe7d2',
 BATCH/'mapping.json':'37e766a2af7f5d8e63b6d5d5feaed3c74e790a8ca15e18b28495121a400cc6f2',
 BATCH/'original.mp3':'38fda14118b96798c6790f663423b1cdb88709e508ab3bc4410eaeb3491c0aa3',
 BATCH/'report.json':'58e78ab638bcaa6696fbd15b1ce3e7c5f81c56e2ad5487c65c2096f56de63874',
 REVIEW/'results.json':'1a59291053f535e4d1d5e0983c7691048ca57f47d179390c7e7c0e49b2e1db12',
 REVIEW/'00469/result.json':'5feedc44f56686b610038ff77d814ccf90300ad28b5be8e39646912d55f21b3b',
 REVIEW/'00469/turn-0000-audit.json':'838ebd9aa12415803b3126b59cbd60537f076b5e2bb478548f99b621d6ece1bf',
 REVIEW/'00469/turn-0001-audit.json':'9d0b1da28e9e06c4a4b8b1ccaecad1fc4124664072f7fe7b787a942c07a36685',
 REVIEW/'00469/raw-0000.wav':'bbd5582fb6f45fcb7cbcba99037a6479c84d6efb5f2ec0f798e57bb44c5ff555',
 REVIEW/'00469/raw-0001.wav':'0dce31e8115975737e36823ccb49e411e1b75c5ee5fe09b5e52462dd17d1d260',
 REVIEW/'00469/part-0000.wav':'42cf67cea505a015ec4a13ffe39ee33cba79e47e7e2d73671876215c172f6f89',
 REVIEW/'00469/part-0001.wav':'2f12c72768bd86c2c75ec859526ba98f793b6da8b528cad0ca00b04ca79c6813',
 REPAIR/'results.json':'e0f5bd811f41f885ef787c5a5825b883964aaf27cfd5df59c4c09059a93ec9b4',
 REPAIR/'00469/result.json':'47a14bad927243a899c9031ed60bad7d33a0f544d39d646f2efe6a6dfeddaed9',
 REPAIR/'00469/attempt-2.wav':'2d182ee62c7a4029fe5239694f7feeb0320e41748ffb7e89a3c924b00ec31692',
}


def normalize(words):
    result=[dict(w) for w in words]
    tokens=[w['word'].strip('.,!?').casefold() for w in result]
    hits=[i for i,w in enumerate(tokens) if w=='radiert']
    if len(hits)!=1: raise ValueError('Exactly one radiert required')
    i=hits[0]
    if tokens[max(0,i-3):i+1] != ['mit','sich','selbst','radiert']:
        raise ValueError('Unexpected context')
    result[i]['word']=result[i]['word'].replace('radiert','addiert')
    return result


def exact(text, words):
    c=r.cleanup.transcript_check(text,words)
    return bool(r.strict_match(text,words) and c['anchor'] and c['anchor']['index']==len(words)-1)


def verify_pins():
    for path, sha in PINS.items():
        if r.digest(path)!=sha: raise ValueError('Pinned input changed')


def limits():
    line=next(x for x in Path('/proc/self/cgroup').read_text().splitlines() if x.startswith('0::'))
    folder=Path('/sys/fs/cgroup')/line[3:].lstrip('/')
    mem=(folder/'memory.max').read_text().strip(); quota,period=(folder/'cpu.max').read_text().split()
    if mem=='max' or int(mem)>4*1024**3 or quota=='max' or int(quota)/int(period)>1.5:
        raise ValueError('4 GiB / 150% cgroup required')


def main():
    limits(); os.umask(0o077)
    with open(ROOT/'.fleet-retake-review.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        verify_pins()
        inventory=r.read(INV); episode,mapping,report=(r.read(BATCH/n) for n in ('episode.json','mapping.json','report.json'))
        r.validate_batch(episode,mapping,report,inventory)
        r.check_source_hashes(BATCH/'original.mp3',BATCH/'report.json',r.read(MANIFEST))
        selected=[x for x in mapping if x['originalInventoryIndex']==469]
        initial=[x for x in r.read(REVIEW/'results.json')['results'] if x['originalInventoryIndex']==469]
        repaired=[x for x in r.read(REPAIR/'results.json')['results'] if x['originalInventoryIndex']==469]
        if (len(selected)!=1 or len(initial)!=1 or len(repaired)!=1 or initial[0]!=r.read(REVIEW/'00469/result.json') or
            repaired[0]!=r.read(REPAIR/'00469/result.json') or initial[0]['originalIdentity']!=IDENTITY or
            initial[0]['editorialRevision']!=selected[0]['editorialRevision'] or
            initial[0]['reasons']!=['assembled ASR mismatch'] or repaired[0]['reasons']!=['reassembled ASR or quiet gate failed']):
            raise ValueError('Unexpected review/revision')
        row=repaired[0]; parts=initial[0]['asrProof']['parts']; timeline={x['turn']:x for x in report['timeline']}
        if [x['turn'] for x in parts]!=[0,1] or ' '.join(x['text'] for x in parts)!=row['exactText']:
            raise ValueError('Unexpected mapped turns')
        attempts=row['assemblyRepair']['attempts']
        if (row['assemblyRepair']['originalReviewSha256']!=PINS[REVIEW/'results.json'] or len(attempts)!=3 or
            attempts[2]['sha256']!=PINS[REPAIR/'00469/attempt-2.wav'] or attempts[2]['paddingSeconds']!=.3 or
            row['sha256']!=attempts[2]['sha256'] or row['path']!=attempts[2]['path']):
            raise ValueError('Unexpected assembly repair provenance')
        with tempfile.TemporaryDirectory(prefix='verify-469-', dir=REPAIR) as temp:
            folder=Path(temp); reconstructed=[]
            for part in parts:
                n=part['turn']; audit=r.read(REVIEW/f'00469/turn-{n:04d}-audit.json'); t=timeline[n]
                if (audit['text']!=t['text'] or audit['sourceStart']!=t['start_s'] or audit['sourceEnd']!=t['end_s'] or
                    audit['sourceSha256']!=PINS[BATCH/'original.mp3'] or audit['reportSha256']!=PINS[BATCH/'report.json'] or
                    audit['rawSha256']!=PINS[REVIEW/f'00469/raw-{n:04d}.wav'] or
                    not exact(audit['text'],audit['whisperWords']) or not exact(audit['text'],audit['parakeetWords']) or
                    part['whisperWords']!=audit['whisperWords'] or part['parakeetWords']!=audit['parakeetWords']):
                    raise ValueError('Chunk provenance or complete dual-ASR failed')
                raw=folder/f'raw-{n}.wav'
                r.command(['ffmpeg','-nostdin','-v','error','-threads','1','-ss',str(t['start_s']),'-t',str(t['end_s']-t['start_s']),'-i',str(BATCH/'original.mp3'),'-ar','16000','-ac','1','-c:a','pcm_s16le',str(raw)])
                if r.digest(raw)!=audit['rawSha256'] or r.cleanup.quiet_intervals(r.samples(raw))!=audit['quietIntervals']:
                    raise ValueError('Raw source or quiet differs')
                ranges=part['keepRanges']; fades,problems=r.cleanup.fade_windows(ranges,audit['quietIntervals'],audit['duration'])
                if problems or len(ranges)!=1 or ranges[0][0]!=0 or any(w[-1]['end'] > ranges[0][1]-fades[0]['out'] for w in (audit['whisperWords'],audit['parakeetWords'])):
                    raise ValueError('Cut or fade is unsafe')
                part_path=folder/f'part-{n}.wav'
                r.renderer.render_clip({'source':str(BATCH/'original.mp3'),'sourceOffset':t['start_s'],'duration':audit['duration']},{'keepRanges':ranges,'fades':fades},part_path)
                if r.digest(part_path)!=PINS[REVIEW/f'00469/part-{n:04d}.wav'] or r.digest(part_path)!=part['sha256']:
                    raise ValueError('Rendered chunk is not reconstructed source')
                reconstructed.append(part_path)
            candidate=folder/'assembled.wav'; repair.assemble(reconstructed,.3,candidate)
            if r.digest(candidate)!=PINS[REPAIR/'00469/attempt-2.wav']:
                raise ValueError('Assembly is not exact concatenation of pinned clips')
            attempt=attempts[2]; quiet=r.cleanup.quiet_intervals(r.samples(candidate))
            if (quiet!=attempt['quietIntervals'] or any(b-a>1 for a,b in quiet) or
                not exact(row['exactText'],normalize(attempt['whisperWords'])) or not exact(row['exactText'],attempt['parakeetWords']) or
                row['asrProof']['whisperWords']!=attempt['whisperWords'] or row['asrProof']['parakeetWords']!=attempt['parakeetWords']):
                raise ValueError('Assembly mismatch, tail or excessive quiet')
        verify_pins()
        out=Path(tempfile.mkdtemp(prefix='scoped-469-radiert-',dir=REVIEW/'assembly-repairs'))
        proof={'inputPins':{str(k):v for k,v in PINS.items()},'attempt':attempts[2],
               'basis':'Exact source slices and quiet fades reconstruct the pinned audio; both original clips and complete Parakeet are exact. Only full-assembly Whisper radiert to addiert in mit sich selbst context is resolved.',
               'humanListeningReview':False, 'audibilityNotVerified':True}
        r.save(out/'raw-proof.json',proof)
        row={**row,'words':normalize(row['words']),'passed':True,'reasons':[], 'scopedEditorialDecision':{'originalReviewSha256':PINS[REVIEW/'results.json'],
             'assemblyReviewSha256':PINS[REPAIR/'results.json'],'audioSha256':row['sha256'],'rawProofSha256':r.digest(out/'raw-proof.json'),
             'basis':proof['basis'],'normalizedField':'words; raw Whisper is preserved in asrProof and raw-proof.json',
             'humanListeningReview':False,'audibilityNotVerified':True}}
        r.save(out/'scoped-results.json',{'sourceSha256':PINS[BATCH/'original.mp3'],'results':[row]})
        print(json.dumps({'output':str(out/'scoped-results.json'),'passed':True,'humanListeningReview':False}),flush=True)


if __name__=='__main__': main()
