"""Offline production client. Receipts stay outside the repo; no on-demand TTS.

python scripts/produce-learning-podcasts.py prepare|submit|status|download 1
Run media review separately before publishing. A server 'completed' is not approval.
"""
import argparse
import hashlib
import http.cookiejar
import json
import os
from pathlib import Path
import urllib.error
import urllib.request
import re
import secrets
import time
from learning_podcast_config import BEST_OF, CONFIG, REPO, SCRIPTS, SOURCE, WORK

BASE = os.environ.get('PODCAST_SERVICE_URL', 'https://arrive-locations-parade-research.trycloudflare.com/podcast').rstrip('/')
WORK.mkdir(parents=True,exist_ok=True,mode=0o700);WORK.chmod(0o700)

def save(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix+'.pending')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2))
    temp.chmod(0o600)
    temp.replace(path)

def prepare(batch):
    folder = WORK/f'batch-{batch}'
    if (folder/'receipt.local.json').exists() or (folder/'submission.local.json').exists():
        raise RuntimeError('Existing synthesis must not be overwritten')
    turns, mapping = [], []
    numbers=CONFIG['batches'][batch-1]
    for position,number in enumerate(numbers):
        files = list(SCRIPTS.glob(f'{number:02d}-*.json'))
        if len(files)!=1: raise RuntimeError(f'Expected exactly one script for {number}')
        authored = json.loads(files[0].read_text())
        source = SOURCE/authored['pathFile']
        lesson = json.loads(source.read_text())
        if lesson.get('podcast'): raise RuntimeError('Do not overwrite an existing lesson podcast')
        if len(authored['coverage']['screens'])!=len(lesson['screens']): raise RuntimeError('Missing screen coverage')
        if authored['title']!=lesson['title']['de']: raise RuntimeError('Title does not match lesson')
        save(folder/('source-'+lesson['key']+'.json'),lesson)
        start = len(turns)
        for i,text in enumerate(authored['turns']):
            if not 8<=len(text.split())<=45 or len(text)>600: raise RuntimeError(f'Unsafe turn length: {number}/{i+1}')
            turns.append({'type':'speech','speaker':'host' if i%2==0 else 'guest','text':text,
                'direction':'warm, gently curious; relaxed, spontaneous, gently spoken' if i%2==0 else 'thoughtful, sincere; easy, spontaneous, gently spoken',
                'pause_after_ms':400})
            if i+1 in authored.get('thinkingAfter',[]): turns.append({'type':'pause','duration_ms':2000})
        mapping.append({'key':lesson['key'],'title':authored['title'],'pathFile':authored['pathFile'],'subject':CONFIG['subject'],'module':CONFIG['module'],
            'firstTurn':start,'endTurn':len(turns),'script':str(files[0].relative_to(REPO)),
            'sourceSha256':hashlib.sha256(source.read_bytes()).hexdigest(),'coverage':authored['coverage']})
        if position<len(numbers)-1: turns.append({'type':'pause','duration_ms':1500})
    episode={'version':'1.0','title':f'{CONFIG["title"]} – Lernpodcasts Paket {batch}','language':'de',
        'speakers':{'host':'reference_s1','guest':'reference_s2'},
        'options':{'best_of':BEST_OF,'temperature':1,'cfg':2.5,'seed':4200+batch},'turns':turns}
    save(folder/'episode.json',episode); save(folder/'mapping.json',mapping)
    print(json.dumps({'batch':batch,'lessons':len(mapping),'bestOf':BEST_OF,'speechTurns':sum(t['type']=='speech' for t in turns),'words':sum(len(t.get('text','').split()) for t in turns)}))

def request(opener, path, data=None, headers=None, timeout=90):
    body=None if data is None else json.dumps(data,ensure_ascii=False).encode()
    return opener.open(urllib.request.Request(BASE+path,data=body,headers={**({'Content-Type':'application/json'} if body else {}),**(headers or {})}),timeout=timeout)

def operate(mode,batch):
    if mode=='prepare': return prepare(batch)
    folder=WORK/f'batch-{batch}'; receipt_path=folder/'receipt.local.json'
    jar=http.cookiejar.CookieJar(); opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    if mode in ('submit','recover'):
        if (folder/'abandoned.local.json').exists():raise RuntimeError('Explicitly abandoned submission: do not resubmit')
        if receipt_path.exists(): print('Existing receipt retained; no duplicate submitted.'); return
        episode=json.loads((folder/'episode.json').read_text())
        digest=hashlib.sha256((folder/'episode.json').read_bytes()).hexdigest()
        pending=folder/'submission.local.json';headers={'Idempotency-Key':'electricity-'+digest}
        if mode=='recover':
            original=json.loads(pending.read_text())
            if original['digest']!=digest or original['base']!=BASE:raise RuntimeError('Recovery must use the exact original episode and service')
            prior_error=folder/'submission-error.local.json'
            failure=json.loads(prior_error.read_text()) if prior_error.exists() else {}
            if failure.get('status')==429 and time.time()<failure.get('retryAt',0):raise RuntimeError('Honor provider Retry-After before retrying a rejected submission')
            cookies=original['cookies']
            if not cookies:
                if failure.get('status')!=429 or failure.get('digest')!=digest:raise RuntimeError('Original session missing and outcome uncertain; do not blindly resubmit')
                # The service rejects 429 before creating a job. Its rate identity
                # is the ingress IP, not this idempotency-only cookie.
                cookies=[{'name':'podcast_client','value':secrets.token_urlsafe(32)}]
                save(pending,{**original,'cookies':cookies})
            if any(not re.fullmatch(r'[A-Za-z0-9_-]+',c['name']) or any(ch in c['value'] for ch in '\r\n;') for c in cookies):raise RuntimeError('Invalid original cookie')
            headers['Cookie']='; '.join(c['name']+'='+c['value'] for c in cookies)
        else:
            if pending.exists():raise RuntimeError('Uncertain prior submission: use recover with the saved session and same idempotency key')
            with request(opener,'/v1/validate',episode) as response:validation=json.load(response)
            save(folder/'validation.json',validation)
            # Establish the opaque idempotency session BEFORE submitting. It is
            # not an access token and cannot change the IP-based rate limit.
            cookies=[{'name':c.name,'value':c.value} for c in jar] or [{'name':'podcast_client','value':secrets.token_urlsafe(32)}]
            headers['Cookie']='; '.join(c['name']+'='+c['value'] for c in cookies)
            save(pending,{'digest':digest,'base':BASE,'cookies':cookies})
        try:
            with request(opener,'/v1/jobs',episode,headers) as response:receipt=json.load(response)
        except urllib.error.HTTPError as error:
            retry=error.headers.get('Retry-After','60')
            save(folder/'submission-error.local.json',{'status':error.code,'digest':digest,'retryAfter':retry,'retryAt':time.time()+(int(retry) if retry.isdigit() else 60),'body':error.read().decode(errors='replace')[:4000]})
            if error.code==429:
                print(json.dumps({'batch':batch,'submitted':False,'httpStatus':429,'retryAfterSeconds':int(retry) if retry.isdigit() else None,'recovery':'Same original cookie, script and idempotency key retained; retry only after the stated delay.'}));return
            raise
        save(receipt_path,{**receipt,'base':BASE})
        print(json.dumps({'batch':batch,'job':receipt['job_id'],'submitted':True})); return
    receipt=json.loads(receipt_path.read_text())
    if receipt['base']!=BASE: raise RuntimeError('Service URL differs from receipt')
    headers={'Authorization':'Bearer '+receipt['job_token']}; endpoint='/v1/jobs/'+receipt['job_id']
    with request(opener,endpoint,headers=headers) as response: status=json.load(response)
    save(folder/'status.json',status)
    print(json.dumps({k:status.get(k) for k in ['state','phase','message','completed_candidates','total_candidates','selected_turns','speech_turns','elapsed_seconds']},ensure_ascii=False))
    if mode=='download' and status['state']=='completed':
        if not (folder/'original.mp3').exists():
            with request(opener,endpoint+'/audio',headers=headers,timeout=300) as response:
                target=folder/'original.pending.mp3'
                with target.open('wb') as output:
                    while chunk:=response.read(1024*1024): output.write(chunk)
                target.chmod(0o600); target.replace(folder/'original.mp3')
        with request(opener,endpoint+'/report',headers=headers,timeout=120) as response: save(folder/'report.json',json.load(response))
        print(json.dumps({'downloadedBytes':(folder/'original.mp3').stat().st_size,'batch':batch}))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['prepare','submit','recover','status','download']); parser.add_argument('batch',type=int,choices=range(1,5))
    args=parser.parse_args()
    if args.batch>len(CONFIG['batches']):parser.error('This series has fewer batches')
    operate(args.mode,args.batch)
