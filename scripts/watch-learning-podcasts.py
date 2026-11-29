"""Resume queued production and local reviews. Never automatically publishes.

PODCAST_ASR_PYTHON=/isolated/venv/bin/python python scripts/watch-learning-podcasts.py
Tokens and logs stay under PODCAST_PRODUCTION_DIR, outside Git/public storage.
"""
import json
import fcntl
import os
from pathlib import Path
import subprocess
import sys
import time
from learning_podcast_config import CONFIG, REPO, WORK

ASR=os.environ['PODCAST_ASR_PYTHON']
lock=(WORK/'watch.lock').open('a')
os.chmod(WORK/'watch.lock',0o600)
try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
except BlockingIOError:raise SystemExit('This podcast series already has an active watcher; no duplicate review started.')
processes={}
hours=float(os.environ.get('PODCAST_WATCH_HOURS','24'))
if not 0<hours<=168:raise RuntimeError('Watch duration must be between zero and 168 hours')
deadline=time.monotonic()+hours*3600

def save(path,value):
    temporary=path.with_suffix('.pending.json');temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2));temporary.chmod(0o600);temporary.replace(path)

while time.monotonic()<deadline or processes:
    overview=[]
    for batch in range(1,len(CONFIG['batches'])+1):
        folder=WORK/f'batch-{batch}'
        if not (folder/'receipt.local.json').exists():continue
        status_file=folder/'status.json'
        status=json.loads(status_file.read_text()) if status_file.exists() else {}
        if status.get('state')!='completed':
            try:
                subprocess.run([sys.executable,str(REPO/'scripts/produce-learning-podcasts.py'),'status',str(batch)],check=True,timeout=100,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
                status=json.loads(status_file.read_text())
            except Exception as error:
                overview.append({'batch':batch,'networkError':str(error),'priorState':status.get('state')});continue
        row={k:status.get(k) for k in ['state','phase','completed_candidates','total_candidates','selected_turns','speech_turns']};row['batch']=batch
        if batch in processes and processes[batch].poll() is not None:
            code=processes.pop(batch).returncode
            save(folder/'review-finished.json',{'exitCode':code,'completedAt':time.time()})
        if status.get('state')=='completed' and not (folder/'review-finished.json').exists() and batch not in processes and len(processes)<2:
            try:
                subprocess.run([sys.executable,str(REPO/'scripts/produce-learning-podcasts.py'),'download',str(batch)],check=True,timeout=420,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
                log=(folder/'review.log').open('ab');os.chmod(folder/'review.log',0o600)
                processes[batch]=subprocess.Popen([ASR,str(REPO/'scripts/review-learning-podcasts.py'),str(batch),'--final-audit'],stdout=log,stderr=subprocess.STDOUT,cwd=REPO)
                log.close();row['reviewStarted']=processes[batch].pid
            except Exception as error:row['reviewStartError']=str(error)
        if batch in processes:row['reviewPid']=processes[batch].pid
        if (folder/'review-finished.json').exists():row['review']=json.loads((folder/'review-finished.json').read_text())
        overview.append(row)
    save(WORK/'watch.json',{'updatedAt':time.time(),'batches':overview,'publication':'Requires explicit editorial approval; no automatic publishing'})
    print(json.dumps(overview,ensure_ascii=False),flush=True)
    if len(overview)==len(CONFIG['batches']) and all('review' in row for row in overview):break
    time.sleep(45)
