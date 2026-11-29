"""Verify exact pinned lesson ASR decisions; never approve audio.

Only the explicitly pinned Schall episode, clips and token positions are in
scope. All other corrections, numbers, negations, additions and tails fail.
Approval and technical proof are private declarations, not authentication or
human listening; no audio edit, adoption or publication occurs.
"""
import argparse
import copy
import fcntl
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import tempfile

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('original_decision_review',HERE/'review-new-lesson-fleet.py')
review=importlib.util.module_from_spec(spec);spec.loader.exec_module(review)
r=review.fleet
PRIVATE=r.PRIVATE
LESSON='natur-und-technik/licht-schall-und-sinne/nwt-schall-und-ohr'
SEGMENT_SHA='e3b5922fe31c8d1346200ca946102796480e70e60067c1ab6df39730dc982ec2'
BINDING_SHA='0bbc5d113e977497d3acfadf32d24105e6b7be9bf089f0a70f8f41c680408c3c'
CASES={
 0:{'clip':'d62ce7b788a1c86066c8eb8ea748f44cf382321e461d373214ec7ebbaf01cda8',
    'text':'Stell dir vor, jemand zupft eine Gitarrensaite und kurz darauf hörst du einen Ton. Was verbindet die Bewegung der Saite mit deinem Ohr?',
    'whisper':[(6,'Gitarrenseite','Gitarrensaite'),(19,'Seite','Saite')],
    'parakeet':[(6,'Gitarrenseite,','Gitarrensaite,'),(19,'Seite','Saite')]},
 2:{'clip':'09f3d772d7ffc8cd1dbfb9981058e45f64ee2408c966ae7492c448c43deca59b',
    'text':'Die Saite ist also eine Schallquelle. Sie versetzt die Luft in Bewegung, und benachbarte Luftteilchen geben diese Bewegung aneinander weiter.',
    'whisper':[(1,'Seite','Saite')],'parakeet':[(1,'Seite','Saite')]},
 10:{'clip':'b14c0438a080de301d633b173ca8f260bf602b8dc51ea8473d52cb33daf3937a',
     'text':'Diese Anzahl pro Sekunde nennen wir Frequenz. Ihre Einheit heißt Hertz. Wenn jemand Hertz sagt, geht es also um Schwingungen pro Sekunde.',
     'whisper':[(10,'Herz.','Hertz.'),(13,'Herz','Hertz')],
     'parakeet':[(10,'Herz.','Hertz.'),(13,'Herz','Hertz')]}}

WAVE_LESSON='physik/akustik/schwingungen-und-wellen'
WAVE_BINDING='ce6a878417eff453940dc7697930af0d3de401e3d5eefa21590a326016963651'
WAVE_SEGMENT='72c8f6deed4cce8551d314a30f64fed4ad74deaad0b1061af5e8bef771dd0ceb'
WAVE_CASES={
 10:{'clip':'e563cbe640a30bcdb220dc216838082d54e161042ea15e12bca1f80e75ea37de',
     'text':'Die Einheit der Frequenz heißt Hertz. Mehr Schwingungen in derselben Zeit bedeuten eine höhere Frequenz und eine kürzere Periodendauer.',
     'whisper':[(5,'Herz.','Hertz.')], 'parakeet':[(5,'Hz.','Hertz.')],
     'decision':'fc7c5d523d5af8b5960716fa26fb1d936e34b6b1b45237d4bdbefda8941c74bd','file':'64170d4b388abb33c58e2df0277eb63c0019531d7e5fa637bec48cb706f823d0'},
 24:{'clip':'982fb6bd4ec9229b67130a88d07f4d94931b4aa4ee628e022d714fb21c7bbe93',
     'text':'Schwingungsfähige Systeme besitzen unter bestimmten Bedingungen typische Eigenfrequenzen. Liegt eine periodische Anregung nahe daran, kann die Antwort besonders groß werden: Das heißt Resonanz.',
     'whisper':[(12,'nah','nahe')], 'parakeet':[],
     'decision':'38bf6a01ac91f7fed2a21431deb20ac75c2362825a630cc821fa394077f57ea6','file':'225c035142da861236d8cd0bf67665e46f23e91b87f0a5370ec6256841ed6d4d'},
 31:{'clip':'f3edeac26cca4cfa154d8655b423bbbf08f0d02218cfd8db36337447785f36a6',
     'text':'Das Ohr empfängt die neuen Druckmuster, und das Gehirn kann darin Laute und Wörter erkennen. So trägt die Welle neben Energie auch Information.',
     'whisper':[(22,'Informationen.','Information.')], 'parakeet':[],
     'decision':'02c2f58dd429a9b1d4f88682020598687ffe218cb36591ba61d816adfb034839','file':'abdba37a0018ba96067eee92620e84a9aba97ace25a2e8382a150cbb2c5c716a'}}


def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def words_sha(words):return hashlib.sha256(json.dumps(words,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def normalize(words,operations):
    if not isinstance(words,list):raise ValueError('Missing raw words')
    out=copy.deepcopy(words);previous=-1.0
    for w in out:
        if not isinstance(w,dict) or not isinstance(w.get('word'),str):raise ValueError('Invalid word')
        a,b=w.get('start'),w.get('end')
        if (any(type(x) not in (int,float) or not math.isfinite(x) for x in (a,b)) or a<previous or a<0 or b<=a):
            raise ValueError('Invalid ASR word times')
        previous=a
    for index,before,after in operations:
        if type(index) is not int or not 0<=index<len(out) or out[index]['word']!=before:
            raise ValueError('Unexpected token or index')
        out[index]['word']=after
    original_tokens=r.review.recognition_tokens(words)[0];modified_tokens=r.review.recognition_tokens(out)[0]
    if (r.review.protected_sequence(original_tokens)!=r.review.protected_sequence(modified_tokens) or
        [x for x in original_tokens if r.review.numerical(x)]!=[x for x in modified_tokens if r.review.numerical(x)]):
        raise ValueError('Protected numeric or negation token changed')
    return out


def verify(decision,batch,binding_path,segment_path,repos=review.REPOS):
    batch,binding_path,segment_path=map(Path,(batch,binding_path,segment_path))
    if not isinstance(decision,dict):
        raise ValueError('Invalid decision schema')
    wave=decision.get('schema')=='independent-asr-variant-assessment-v1'
    turn=decision.get('turn')
    cases=WAVE_CASES if wave else CASES
    if not wave and decision.get('schema')!='new-lesson-original-asr-decision-v1':raise ValueError('Invalid decision schema')
    if type(turn) is not int or turn not in cases:raise ValueError('No approved scoped case')
    case=cases[turn]
    if wave:
        if words_sha(decision)!=case['decision']:raise ValueError('Pinned decision differs')
        author,reviewer='source-script-author-not-authenticated',decision['reviewerId']
    else:
        author,reviewer=decision.get('authorId'),decision.get('reviewerId')
        if (decision.get('approved') is not True or decision.get('independentReview') is not True or
            not isinstance(author,str) or not author.strip() or not isinstance(reviewer,str) or not reviewer.strip() or
            author.strip().casefold()==reviewer.strip().casefold() or not isinstance(decision.get('reason'),str) or not decision['reason'].strip()):
            raise ValueError('Missing independent reviewer declaration')
    lesson,binding_sha,segment_sha=(WAVE_LESSON,WAVE_BINDING,WAVE_SEGMENT) if wave else (LESSON,BINDING_SHA,SEGMENT_SHA)
    if (digest(binding_path)!=binding_sha or digest(segment_path)!=segment_sha or
        decision.get('sourceBindingSha256')!=binding_sha or decision.get('sourceSegmentReviewSha256')!=segment_sha or
        decision.get('lessonId')!=lesson or decision.get('clipSha256')!=case['clip']):
        raise ValueError('Binding, lesson, clip or review mismatch')
    binding=r.read(binding_path);segment=r.read(segment_path)
    episode,timeline=review.validate(batch,binding,repos)
    actual_inputs={n:digest(p) for n,p in review.input_paths(batch,binding).items()}
    if (binding.get('lessonId')!=lesson or binding.get('releaseApproved') is not False or
        segment.get('schema')!='new-lesson-segment-review-v1' or segment.get('passed') is not False or
        segment.get('binding')!=binding or segment.get('bindingSha256')!=binding_sha or segment.get('inputs')!=actual_inputs):
        raise ValueError('Source review is not bound to current inputs')
    for key,field in (('sourceSha256','sourceSha256'),('scriptSha256','scriptSha256'),('episodeSha256','episode.json'),
                      ('reportSha256','report.json'),('audioSha256','original.mp3')):
        expected=binding[key] if key in ('sourceSha256','scriptSha256') else actual_inputs[field]
        if (key in ('sourceSha256','scriptSha256') or not wave) and decision.get(key)!=expected:raise ValueError('Decision source SHA mismatch')
    rows=segment.get('turns');items=[t for t in timeline if t['turn']==turn]
    if not isinstance(rows,list) or len(rows)!=len(timeline) or len(items)!=1:
        raise ValueError('Incomplete timeline or review')
    if [(x.get('turn'),x.get('text')) for x in rows]!=[(x['turn'],x['text']) for x in timeline]:
        raise ValueError('Review missing, duplicated or reordered')
    row=next(x for x in rows if x['turn']==turn);item=items[0]
    clip=segment_path.parent/f'turn-{turn:04d}.wav'
    if (row.get('passed') is not False or row.get('text')!=case['text'] or episode['turns'][turn]['text']!=case['text'] or
        row.get('clipSha256')!=case['clip'] or clip.is_symlink() or digest(clip)!=case['clip']):
        raise ValueError('Original held clip differs')
    with tempfile.TemporaryDirectory(prefix='lesson-decision-clip-') as temp:
        extracted=Path(temp)/'clip.wav'
        r.command(['ffmpeg','-nostdin','-v','error','-threads','1','-ss',str(item['start_s']),'-t',str(item['end_s']-item['start_s']),
                   '-i',str(batch/'original.mp3'),'-ar','16000','-ac','1','-c:a','pcm_s16le','-y',str(extracted)])
        if digest(extracted)!=case['clip']:raise ValueError('Clip is not source timeline slice')
    results={}
    for model,field in (('whisper','whisperWords'),('parakeet','parakeetWords')):
        original=row[field];operation=[list(x) for x in case[model]]
        if decision.get(model+'RawWordsSha256')!=words_sha(original) or decision.get(model+'Operations')!=operation:
            raise ValueError('Raw words or allowed tokens differ')
        modified=normalize(original,case[model])
        if (r.review.recognition_tokens(modified)[0]!=r.review.tokens(case['text']) or
            not review.exact(case['text'],modified)):
            raise ValueError('Normalized complete transcript or tail differs')
        if any(w['end']>row['duration']+.02 for w in original):raise ValueError('Word exceeds clip duration')
        results[model]={'rawWordsSha256':words_sha(original),'normalizedWordsSha256':words_sha(modified),
                        'rawWords':original,'normalizedWords':modified,'operations':operation}
    if digest(binding_path)!=binding_sha or digest(segment_path)!=segment_sha or digest(clip)!=case['clip']:
        raise ValueError('Evidence changed during decision')
    if {n:digest(p) for n,p in review.input_paths(batch,binding).items()}!=actual_inputs:
        raise ValueError('Original source inputs changed')
    return {'schema':'new-lesson-original-asr-decision-proof-v1','lessonId':lesson,'turn':turn,
            'sourceBindingSha256':binding_sha,'sourceSegmentReviewSha256':segment_sha,'clipSha256':case['clip'],
            'sourceInputs':actual_inputs,'sourceSha256':binding['sourceSha256'],'scriptSha256':binding['scriptSha256'],
            'authorId':author.strip(),'reviewerId':reviewer.strip(),'independentReview':True,
            'decisionReason':decision['reason'],'decisionReviewLimitations':decision.get('reviewLimitations',decision.get('limitations')), 'models':results,
            'diagnosticPassed':True,'releaseApproved':False,'adoptionAllowed':False,'humanListeningReview':False,
            'limitations':'Only listed homophone spellings; no human listening, identity authentication or whole-lesson approval.'}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('batch','binding','segment-review','decision','output'):parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--decision-sha256',required=True)
    args=parser.parse_args()
    for p in (args.batch,args.binding,args.segment_review,args.decision):
        if not p.is_absolute() or p.is_symlink() or not p.exists() or not p.resolve().is_relative_to(PRIVATE):
            raise ValueError('Private production inputs required')
    for p in (args.binding,args.segment_review,args.decision):
        if not p.is_file() or p.stat().st_mode&0o077 or p.parent.stat().st_mode&0o077:raise ValueError('Evidence must be private')
    output=args.output.absolute()
    if (output.exists() or output.is_symlink() or not output.resolve().is_relative_to(PRIVATE) or
        not output.parent.is_dir() or output.parent.stat().st_mode&0o077):raise ValueError('Output must be a new private file')
    if not re.fullmatch(r'[0-9a-f]{64}',args.decision_sha256) or digest(args.decision)!=args.decision_sha256:
        raise ValueError('Decision SHA mismatch')
    declared=r.read(args.decision)
    if declared.get('schema')=='independent-asr-variant-assessment-v1':
        case=WAVE_CASES.get(declared.get('turn'))
        if not case or args.decision_sha256!=case['file']:raise ValueError('Unpinned decision file')
    os.umask(0o077)
    with open(PRIVATE/'.fleet-retake-review.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        proof=verify(r.read(args.decision),args.batch,args.binding,args.segment_review)
        if digest(args.decision)!=args.decision_sha256:raise ValueError('Decision changed')
        proof['decisionSha256']=args.decision_sha256
        r.save(output,proof)
    print(json.dumps({'output':str(output),'diagnosticPassed':True,'releaseApproved':False,'humanListeningReview':False}))


if __name__=='__main__':main()
