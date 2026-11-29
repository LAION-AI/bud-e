"""Stage explicitly approved public audio/transcript; output metadata, not source edits.

Review result.json/finalAudit and every flagged turn first. --reason documents
editorial text review, NOT a human listening test. Source changes use apply_patch.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from learning_podcast_config import CONFIG, REPO, SOURCE, WORK

PUBLIC=Path(os.environ.get('LEARNING_AUDIO_DIR','/var/lib/bude-learning-audio'))

def speech_lines(mapping,episode,reviews):
    by_turn={row['turn']:row for row in reviews}
    lines=[]
    for index,turn in enumerate(episode['turns'][mapping['firstTurn']:mapping['endTurn']],mapping['firstTurn']):
        if turn['type']=='speech':
            row=by_turn[index]
            if row['text']!=turn['text'] and (row.get('originalText')!=turn['text'] or not row.get('replacement')):raise RuntimeError('Unexplained transcript rewrite')
            lines.append(('Stimme 1: ' if turn.get('speaker')=='host' else 'Stimme 2: ')+row['text'])
        else:lines.append('[Denkpause: 2 Sekunden]')
        lines.append('')
    return lines

def stage(batch,key,reason):
    if not reason.strip():raise RuntimeError('Editorial reason required')
    folder=WORK/f'batch-{batch}';mapping=next(m for m in json.loads((folder/'mapping.json').read_text()) if m['key']==key)
    if mapping.get('kind','lesson')!='lesson':raise RuntimeError('Retakes are not whole lessons and cannot be published on their own')
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,99}',key):raise RuntimeError('Unsafe key')
    basename=CONFIG['audioPrefix']+'-'+key+'-de'
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,99}',basename):raise RuntimeError('Podcast filename exceeds the reader URL contract')
    output=folder/key;result=json.loads((output/'result.json').read_text());reviews=json.loads((output/'review.json').read_text())
    authored=json.loads((REPO/mapping['script']).read_text())
    if [r['text'] for r in reviews]!=authored['turns']:raise RuntimeError('Review does not cover the complete authored lesson')
    audio=output/'reviewed.mp3'
    digest=hashlib.sha256(audio.read_bytes()).hexdigest()
    if result['sha256']!=digest or any(r['needsReview'] for r in reviews):raise RuntimeError('Audio changed or unresolved review flags')
    rewrites=[{'turn':r['turn'],'before':r['originalText'],'after':r['text']} for r in reviews if r.get('originalText')]
    if result.get('editorialRewrites',[])!=rewrites:raise RuntimeError('Rewritten transcript does not match the assembled audio review')
    if not result.get('finalAudit') or not result['finalAudit'].get('transcript'):raise RuntimeError('Full audio audit missing')
    # Never let a review of an older lesson silently approve a changed one.
    if mapping.get('subject',CONFIG['subject'])!=CONFIG['subject'] or mapping.get('module',CONFIG['module'])!=CONFIG['module']:raise RuntimeError('Wrong series for this receipt')
    source=SOURCE/mapping['pathFile']
    lesson=json.loads(source.read_text())
    if hashlib.sha256(source.read_bytes()).hexdigest()!=mapping['sourceSha256']:
        prior=json.loads((folder/('source-'+key+'.json')).read_text())
        current=dict(lesson);current.pop('podcast',None)
        if current!=prior:raise RuntimeError('Lesson changed since script was compiled')
    subprocess.run(['ffmpeg','-nostdin','-v','error','-i',str(audio),'-f','null','-'],check=True,stdout=subprocess.DEVNULL)
    PUBLIC.mkdir(parents=True,exist_ok=True,mode=0o755)
    target=PUBLIC/(basename+'.mp3')
    if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest()!=digest:raise RuntimeError('Refuse to replace a different published recording')
    temp=PUBLIC/('.'+basename+'.pending')
    shutil.copyfile(audio,temp);temp.chmod(0o644);temp.replace(target)
    episode=json.loads((folder/'episode.json').read_text())
    lines=[mapping['title'],'','KI-generiertes Hörskript zum Lernpfad.','']
    lines.extend(speech_lines(mapping,episode,reviews))
    lines.extend(['Quellen zu den Inhalten:'])
    for screen in lesson['screens']:
        for block in screen['blocks']:
            if block.get('kind')=='sources':
                for item in block['items']:lines.append(item['label']['de']+': '+item['url'])
    transcript=PUBLIC/(basename+'.txt');text='\n'.join(lines)
    if transcript.exists() and transcript.read_text()!=text:raise RuntimeError('Refuse to replace a different published script')
    temporary=PUBLIC/('.'+basename+'.text.pending');temporary.write_text(text);temporary.chmod(0o644);temporary.replace(transcript)
    metadata={'src':'/learning-audio/'+basename+'.mp3','language':'de','filename':key+'.mp3',
        'transcript':'/learning-audio/'+basename+'.txt','durationSeconds':result['durationSeconds']}
    release={'pathFile':mapping['pathFile'],'subject':CONFIG['subject'],'module':CONFIG['module'],'key':key,'podcast':metadata,'sha256':digest,'bytes':result['bytes'],'bestOf':episode['options']['best_of'],'editorialRewrites':result.get('editorialRewrites',[]),
        'approval':{'kind':'editorial text/ASR review','reason':reason,'humanListeningReview':False}}
    (output/'release.json').write_text(json.dumps(release,ensure_ascii=False,indent=2));(output/'release.json').chmod(0o600)
    print(json.dumps(release,ensure_ascii=False))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('batch',type=int,choices=range(1,5));parser.add_argument('key');parser.add_argument('--reason',required=True)
    args=parser.parse_args();stage(args.batch,args.key,args.reason)
