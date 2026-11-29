"""Local, independent speech review and explicit editorial cuts, never reranking.

Use an isolated Python environment with faster-whisper and num2words.
python scripts/review-learning-podcasts.py 1 [--final-audit]
Does not publish, alter lessons, use provider keys or modify synthesis jobs.
"""
import argparse
from difflib import SequenceMatcher
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import unicodedata
import wave
from learning_podcast_config import CONFIG, WORK

MODEL_CACHE='/var/lib/bude-podcast-production/atommodell-20261109/asr-model'

def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    temp=path.with_suffix(path.suffix+'.pending')
    temp.write_text(json.dumps(value,ensure_ascii=False,indent=2));temp.chmod(0o600);temp.replace(path)

def run(args):
    result=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=False)
    if result.returncode: raise RuntimeError(result.stderr.decode(errors='replace')[-2000:])
    return result.stdout

def number_words(value):
    from num2words import num2words
    if re.fullmatch(r'[1-9]\d{0,2}(\.\d{3})+',value): value=value.replace('.','')
    elif '.' in value:value=value.replace('.',',')
    if ',' in value:
        integer,fraction=value.split(',',1)
        return num2words(int(integer),lang='de')+' komma '+' '.join(num2words(int(c),lang='de') for c in fraction)
    return num2words(int(value),lang='de')

def tokens(text):
    text=unicodedata.normalize('NFKC',text.lower()).replace('ß','ss')
    text=text.replace('é','e').replace('è','e').replace('ê','e')
    text=re.sub(r'\bdas selbe\b','dasselbe',text)
    # ASR often formats spoken numbers as digits; keep their actual values.
    text=re.sub(r'\d+(?:[.,]\d+)*',lambda m:' '+number_words(m.group())+' ',text).replace('ß','ss')
    text=text.replace('%',' prozent ').replace('ω',' ohm ')
    text=re.sub(r'\beinhundert','hundert',text);text=re.sub(r'\beintausend','tausend',text)
    units={'mm':'millimeter','km':'kilometer','ma':'milliampere','a':'ampere','v':'volt','w':'watt','c':'coulomb','j':'joule','kw':'kilowatt','kwh':'kilowattstunden'}
    for short,full in units.items():text=re.sub(r'\b'+short+r'\b',full,text)
    return ['ein' if word=='eins' else word for word in re.findall(r'[a-zäöü]+',text)]

def recognition_tokens(words):
    result=[];owners=[];i=0
    while i<len(words):
        value=words[i]['word'];last=i
        # ASR may timestamp '100' and '.000' or '0' and ',07' separately.
        # Join only numeric punctuation fragments, never unrelated speech.
        while re.fullmatch(r'\d+(?:[.,]\d+)*',value) and last+1<len(words) and re.fullmatch(r'[.,]\d+',words[last+1]['word']):
            last+=1;value+=words[last]['word']
        chunk=tokens(value);result.extend(chunk);owners.extend([last]*len(chunk));i=last+1
    return result,owners

def numerical(word):
    return word in {'null','zwei','drei','vier','fünf','sechs','sieben','acht','neun','zehn','elf','zwölf','million','millionen','milliarde','milliarden','komma'} or any(part in word for part in ['hundert','tausend','zwanzig','dreissig','vierzig','fünfzig','sechzig','siebzig','achtzig','neunzig','zehn'])

def protected_sequence(words):
    result=[]
    for word in words:
        if word.startswith('positiv'):result.append('positiv')
        elif word.startswith('negativ'):result.append('negativ')
        elif word.startswith('kein'):result.append('kein')
        elif word in {'nicht','niemals','nur','ohne','plus','minus'}:result.append(word)
    return result

def without_nulls(value):
    if isinstance(value,dict):return {k:without_nulls(v) for k,v in value.items() if v is not None}
    if isinstance(value,list):return [without_nulls(v) for v in value]
    return value

def report_script_matches(reported, authored):
    """Only permit the two documented optional producer defaults.

    The replacement producer's actual OpenAPI Options schema defaults both
    flags to true. Reports may materialize those defaults even when the exact
    submitted episode omitted them. Explicit authored values, voices, models,
    speech, options and all other fields remain strict. Never alter a report.
    """
    reported, authored = without_nulls(reported), without_nulls(authored)
    if not isinstance(reported, dict) or not isinstance(authored, dict):
        return False
    reported = {**reported}
    options = reported.get('options')
    expected = authored.get('options')
    if isinstance(options, dict) and isinstance(expected, dict):
        options = {**options}
        for key in ('sidon_enhancement', 'voice_conversion'):
            if key not in expected and options.get(key) is True:
                options.pop(key)
        reported['options'] = options
    def equal(first, second):
        if isinstance(first, bool) or isinstance(second, bool):
            return type(first) is type(second) and first == second
        if isinstance(first, dict) and isinstance(second, dict):
            return first.keys() == second.keys() and all(equal(first[k], second[k]) for k in first)
        if isinstance(first, list) and isinstance(second, list):
            return len(first) == len(second) and all(equal(a, b) for a, b in zip(first, second))
        return first == second
    return equal(reported, authored)

def prefix_match(expected,words):
    ref=tokens(expected);hyp,owners=recognition_tokens(words)
    if not ref or not hyp:return {'needsReview':True,'reason':'Leere Spracherkennung'}
    # Levenshtein against prefixes: preserve first complete rendition, not repeats.
    costs=[list(range(len(hyp)+1))]
    for i,a in enumerate(ref,1):
        row=[i]
        for j,b in enumerate(hyp,1):row.append(min(costs[-1][j]+1,row[-1]+1,costs[-1][j-1]+(a!=b)))
        costs.append(row)
    end=min(range(1,len(hyp)+1),key=lambda j:(costs[-1][j],j))
    distance=costs[-1][end];observed=hyp[:end]
    tail=hyp[end:]
    # Exact negations/numerical content must not silently disappear.
    changes=[(tag,ref[i:j],observed[k:l]) for tag,i,j,k,l in SequenceMatcher(None,ref,observed,autojunk=False).get_opcodes() if tag!='equal']
    protected=any(protected_sequence(a)!=protected_sequence(b) or [x for x in a if numerical(x)]!=[x for x in b if numerical(x)] for _,a,b in changes)
    ending=len(ref)>=2 and ref[-2:]==observed[-2:]
    unexpected=any(tag=='insert' and len(b)>1 or tag=='replace' and max(len(a),len(b))>3 for tag,a,b in changes)
    needs=distance/max(len(ref),1)>.13 or protected or not ending or unexpected
    return {'needsReview':needs,'distance':distance,'relativeDistance':distance/len(ref),
        'protectedDifference':protected,'endingMatched':ending,'lastWordIndex':owners[end-1],
        'tailWordIndex':owners[end] if end<len(owners) else None,'tail':' '.join(tail),
        'differences':[{'kind':tag,'script':' '.join(a),'asr':' '.join(b)} for tag,a,b in changes]}

def quiet_intervals(path):
    import numpy as np
    with wave.open(str(path),'rb') as source:
        rate=source.getframerate()
        if source.getnchannels()!=1 or source.getsampwidth()!=2:raise RuntimeError('Expected mono PCM16')
        samples=np.frombuffer(source.readframes(source.getnframes()),dtype='<i2').astype('float32')/32768
    size=round(rate*.01);complete=len(samples)//size
    rms=np.sqrt(np.mean(samples[:complete*size].reshape(complete,size)**2,axis=1))
    quiet=rms<10**(-32/20);intervals=[];start=None
    for i,value in enumerate(quiet):
        if value and start is None:start=i
        if start is not None and (not value or i==len(quiet)-1):
            end=i if not value else i+1
            if end-start>=12:intervals.append((start*.01,end*.01))
            start=None
    return intervals

def tail_cut(match,words,duration,quiet):
    """Return a safe cut or None. Uncertain gaps never become guessed cuts."""
    if match.get('needsReview') or not match.get('tail'):return None
    last=words[match['lastWordIndex']];next_word=words[match['tailWordIndex']]
    if last['probability']<.75:return None
    if next_word['start']-last['end']>=.35:
        cut=last['end']+.15
        if cut<duration and cut<next_word['start']-.1:return cut
    for start,end in quiet:
        if end-start>=.25 and start>last['start']+.2 and start-.08<=last['end']<=end+.08:
            cut=(start+end)/2
            if cut<next_word['start']-.08 and cut<duration:return cut
    return None

def transcribe(model,path):
    segments,_=model.transcribe(str(path),language='de',word_timestamps=True,condition_on_previous_text=False,beam_size=5)
    return [{'word':w.word.strip(),'start':w.start,'end':w.end,'probability':w.probability} for s in segments for w in s.words]

def review(batch,final_audit=False,only=None):
    from faster_whisper import WhisperModel
    folder=WORK/f'batch-{batch}'
    report=json.loads((folder/'report.json').read_text());episode=json.loads((folder/'episode.json').read_text())
    mappings=json.loads((folder/'mapping.json').read_text())
    if report['job']['state']!='completed':raise RuntimeError('Synthesis not complete')
    if without_nulls(report['script'])!=without_nulls(episode):raise RuntimeError('Server script differs; review provenance')
    expected=[i for i,t in enumerate(episode['turns']) if t['type']=='speech']
    if [t['turn'] for t in report['timeline']]!=expected:raise RuntimeError('Missing, duplicated or out-of-order speech in completed job')
    original_hash=hashlib.sha256((folder/'original.mp3').read_bytes()).hexdigest()
    overrides=json.loads((folder/'editorial-overrides.json').read_text()) if (folder/'editorial-overrides.json').exists() else {}
    model=WhisperModel('small',device='cpu',compute_type='int8',cpu_threads=3,download_root=MODEL_CACHE)
    rows=[]
    for entry in report['timeline']:
        index=entry['turn'];source=folder/f'clip-{index:04}.wav';rowfile=folder/f'review-{index:04}.json'
        # Resume only the exact source/timeline and script.
        identity=hashlib.sha256((original_hash+json.dumps(entry,sort_keys=True)).encode()).hexdigest()
        if rowfile.exists():
            row=json.loads(rowfile.read_text())
            if row['identity']!=identity:raise RuntimeError('Review checkpoint differs from source')
            # Reuse expensive ASR, but reevaluate current gates and discard stale overrides.
            words=row['words'];match=prefix_match(entry['text'],words)
            cut=tail_cut(match,words,row['sourceDuration'],row['quietIntervals'])
            row.update(text=entry['text'],match=match,endSeconds=cut or row['sourceDuration'],editorialTailCut=cut is not None,needsReview=match['needsReview'] or bool(match.get('tail') and cut is None))
            row.pop('editorialOverride',None)
            row.pop('replacement',None)
            row.pop('originalText',None)
        else:
            duration=entry['end_s']-entry['start_s']
            run(['ffmpeg','-nostdin','-v','error','-y','-i',str(folder/'original.mp3'),'-ss',str(entry['start_s']),'-t',str(duration),'-ar','16000','-ac','1','-c:a','pcm_s16le',str(source)])
            words=transcribe(model,source);match=prefix_match(entry['text'],words)
            quiet=quiet_intervals(source);cut=tail_cut(match,words,duration,quiet)
            needs=match['needsReview'] or bool(match.get('tail') and cut is None)
            row={'identity':identity,'turn':index,'text':entry['text'],'asr':' '.join(w['word'] for w in words),
                'words':words,'match':match,'quietIntervals':quiet,'sourceStart':entry['start_s'],'sourceDuration':duration,
                'endSeconds':cut or duration,'editorialTailCut':cut is not None,'needsReview':needs}
        if str(index) in overrides:
            change=overrides[str(index)]
            if not change.get('note') or change.get('identity')!=identity:raise RuntimeError('Editorial override must be explained and tied to this exact audio')
            if change.get('replacement'):
                replacement=change['replacement'];path=Path(replacement['path']).resolve()
                if not path.is_relative_to(WORK.resolve()) or path.suffix!='.mp3':raise RuntimeError('Retake must be a private production MP3 within this series')
                if hashlib.sha256(path.read_bytes()).hexdigest()!=replacement['sha256']:raise RuntimeError('Retake differs from approved audio')
                duration=float(json.loads(run(['ffprobe','-v','error','-show_format','-of','json',str(path)]))['format']['duration'])
                if not .1<duration<60:raise RuntimeError('Unexpected single-turn retake duration')
                rewritten=change.get('replacementText',entry['text'])
                if not isinstance(rewritten,str) or not 8<=len(rewritten.split())<=45 or len(rewritten)>600:raise RuntimeError('Invalid editorial replacement text')
                row={**row,'text':rewritten,'endSeconds':duration,'editorialTailCut':False,'replacement':replacement,'needsReview':False,'editorialOverride':change}
                if rewritten!=entry['text']:row['originalText']=entry['text']
            else:
                if change.get('replacementText'):raise RuntimeError('A rewrite requires a separately reviewed replacement recording')
                end=change.get('endSeconds',row['endSeconds'])
                if not 0<end<=row['sourceDuration']:raise RuntimeError('Editorial cut exceeds source')
                row={**row,'endSeconds':end,'editorialTailCut':end<row['sourceDuration'],'needsReview':False,'editorialOverride':change}
        save(rowfile,row);rows.append(row)
        print(json.dumps({'batch':batch,'turn':index,'reviewed':len(rows),'total':len(report['timeline']),'tailCut':row['editorialTailCut'],'needsReview':row['needsReview']},ensure_ascii=False),flush=True)
    save(folder/'review.json',rows)
    for mapping in mappings:
        if only and mapping['key'] not in only.split(','):continue
        target=folder/mapping['key'];target.mkdir(exist_ok=True,mode=0o700)
        omitted=set(mapping.get('omitTurns',[]))
        if omitted and mapping.get('kind')!='retake':raise RuntimeError('Only an explicitly edited retake may omit whole contributions')
        selected=[r for r in rows if mapping['firstTurn']<=r['turn']<mapping['endTurn'] and r['turn'] not in omitted]
        if not selected:raise RuntimeError('No speech in selected mapping')
        save(target/'review.json',selected)
        if any(r['needsReview'] for r in selected):
            print(json.dumps({'lesson':mapping['key'],'needsReview':[r['turn'] for r in selected if r['needsReview']]}),flush=True);continue
        filters=[];cursor=0;timeline=[];inputs=[str(folder/'original.mp3')]
        for row in selected:
            if row.get('replacement') and row['replacement']['path'] not in inputs:inputs.append(row['replacement']['path'])
        for i,row in enumerate(selected):
            entry=next(t for t in report['timeline'] if t['turn']==row['turn'])
            next_entry=next((t for t in report['timeline'] if i+1<len(selected) and t['turn']==selected[i+1]['turn']),None)
            gap=max(0,next_entry['start_s']-entry['end_s']) if next_entry else 0
            if next_entry and any(row['turn']<turn<next_entry['turn'] for turn in omitted):
                gap=episode['turns'][row['turn']].get('pause_after_ms',400)/1000
            duration=row['endSeconds'];fade=f',afade=t=out:st={duration-.03}:d=0.03' if row['editorialTailCut'] else ''
            source_index=inputs.index(row['replacement']['path']) if row.get('replacement') else 0
            source_start=0 if row.get('replacement') else row['sourceStart']
            filters.append(f'[{source_index}:a]atrim=start={source_start}:end={source_start+duration},asetpts=PTS-STARTPTS{fade},apad=pad_dur={gap}[t{i}]')
            timeline.append({'turn':row['turn'],'start':cursor,'end':cursor+duration,'gapAfter':gap,'tailEdited':row['editorialTailCut'],'retake':bool(row.get('replacement'))});cursor+=duration+gap
        filters.append(''.join(f'[t{i}]' for i in range(len(selected)))+f'concat=n={len(selected)}:v=0:a=1,alimiter=limit=0.84:level=0[out]')
        output=target/'reviewed.mp3'
        run(['ffmpeg','-nostdin','-v','error','-y',*[item for path in inputs for item in ['-i',path]],'-filter_complex',';'.join(filters),'-map','[out]','-ar','48000','-ac','1','-c:a','libmp3lame','-b:a','128k','-metadata','title='+mapping['title'],str(output)])
        run(['ffmpeg','-nostdin','-v','error','-i',str(output),'-f','null','-'])
        probe=json.loads(run(['ffprobe','-v','error','-show_format','-show_streams','-of','json',str(output)]))
        audio=next(s for s in probe['streams'] if s['codec_type']=='audio')
        if audio['codec_name']!='mp3' or audio['channels']!=1 or int(audio['bit_rate'])!=128000:raise RuntimeError('Unexpected output format')
        duration=float(probe['format']['duration'])
        if abs(duration-cursor)>.2:raise RuntimeError('Assembly duration mismatch')
        result={'key':mapping['key'],'durationSeconds':duration,'bytes':output.stat().st_size,'sha256':hashlib.sha256(output.read_bytes()).hexdigest(),'timeline':timeline,
            'tailEdits':sum(r['editorialTailCut'] for r in selected),'retakes':sum(bool(r.get('replacement')) for r in selected),'omittedTurns':sorted(omitted),
            'editorialRewrites':[{'turn':r['turn'],'before':r['originalText'],'after':r['text']} for r in selected if r.get('originalText')],
            'humanListeningReview':False,'approved':False}
        if final_audit:
            final_words=transcribe(model,output);script=' '.join(r['text'] for r in selected)
            a,b=tokens(script),recognition_tokens(final_words)[0]
            differences=[{'kind':tag,'script':' '.join(a[i:j]),'asr':' '.join(b[k:l])} for tag,i,j,k,l in SequenceMatcher(None,a,b,autojunk=False).get_opcodes() if tag!='equal']
            contextual=[]
            for position,row in zip(timeline,selected):
                clip_words=[{**w,'start':max(0,w['start']-position['start']),'end':max(0,w['end']-position['start'])} for w in final_words if position['start']<=(w['start']+w['end'])/2<position['end']]
                matched=prefix_match(row['text'],clip_words)
                proposed=tail_cut(matched,clip_words,row['endSeconds'],row['quietIntervals']) if not row.get('replacement') else None
                if matched['needsReview'] or matched.get('tail'):
                    contextual.append({'turn':row['turn'],'identity':row['identity'],'text':row['text'],'asr':' '.join(w['word'] for w in clip_words),'match':matched,'proposedEndSeconds':proposed,'words':clip_words})
            result['finalAudit']={'transcript':' '.join(w['word'] for w in final_words),'differences':differences,'contextReview':contextual,'words':final_words}
        save(target/'result.json',result)
        print(json.dumps({'lesson':mapping['key'],'assembled':True,'durationSeconds':duration,'tailEdits':result['tailEdits'],'needsHumanApproval':True}),flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('batch',type=int,choices=range(1,5));parser.add_argument('--final-audit',action='store_true');parser.add_argument('--only',help='Rebuild/recheck only these comma-separated lesson keys after an editorial change')
    args=parser.parse_args()
    if args.batch>len(CONFIG['batches']):parser.error('This series has fewer batches')
    review(args.batch,args.final_audit,args.only)
