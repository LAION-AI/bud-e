"""Resumable German Best-of-8 production queue; NEVER publishes or invents scripts.

Discovers newly authored scripts from the complete rollout registry. A single
locked worker submits a bounded queue, honours saved idempotency sessions and
rate limits, downloads completed audio, and bounds independent CPU-ASR reviews.
Missing scripts and editorial warnings remain explicit, not 'running' or 'live'.
"""
import argparse
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

REPO = Path(__file__).resolve().parents[1]
DEFAULT_STORE = Path('/mnt/md3/spirit/bude-podcast-production/rollout-de-20261111')


def read(path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix(path.suffix + '.pending')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2))
    temporary.chmod(0o600)
    temporary.replace(path)


def inventory(repo=REPO):
    registry = read(repo / 'docs/podcast-rollout-de.json')
    if registry['language'] != 'de' or registry['bestOf'] != 8:
        raise RuntimeError('Only the approved German Best-of-8 rollout is supported')
    tasks = []
    for series in registry['series']:
        if not series.get('workDate'):
            raise RuntimeError('Do not reuse an older Best-of-4 production store')
        work = Path('/mnt/md3/spirit/bude-podcast-production') / (series['scope'] + '-' + series['workDate'])
        for batch, numbers in enumerate(series['batches'], 1):
            targets = [next(p for p in registry['paths']
                            if p['scope'] == series['scope'] and p['number'] == n) for n in numbers]
            tasks.append({'id': series['scope'] + '/' + str(batch), 'series': series,
                          'batch': batch, 'folder': work / f'batch-{batch}', 'targets': targets})
    return registry, tasks


def load_selection(path):
    """Freeze a finite, explicit production order; no accidental extra lessons."""
    if path is None:
        return None
    manifest = read(path)
    if not isinstance(manifest, dict) or manifest.get('language') != 'de' or manifest.get('bestOf') != 8:
        raise RuntimeError('Selection must explicitly request German Best-of-8')
    paths = manifest.get('paths', [])
    ids = [p.get('id') for p in paths if isinstance(p, dict)]
    if (not ids or len(ids) != len(paths) or any(not isinstance(i, str) or not i for i in ids)
            or len(set(ids)) != len(ids) or manifest.get('requested') != len(ids)):
        raise RuntimeError('Selection must contain exactly the requested unique learning paths')
    return set(ids)


def select_tasks(tasks, wanted):
    if wanted is None:
        return tasks
    selected, found = [], set()
    for task in tasks:
        ids = {p['id'] for p in task['targets']}
        if ids & wanted:
            if not ids <= wanted:
                raise RuntimeError('Selected lesson shares a batch with an unrequested lesson; split before submitting')
            selected.append(task)
            found.update(ids)
    if found != wanted:
        raise RuntimeError('Selection contains unknown learning paths')
    return selected


def readiness(task, repo=REPO):
    """Do not submit a partly published batch or mechanically fabricate scripts."""
    try:
        return script_readiness(task, repo)
    except (OSError, ValueError, KeyError, TypeError):
        return 'invalid-script'


def script_readiness(task, repo):
    scripts = repo / 'podcast-scripts' / task['series']['scripts']
    for target in task['targets']:
        lesson = read(repo / target['source'])
        if lesson.get('podcast'):
            return 'already-published'
        files = list(scripts.glob(f'{target["number"]:02d}-*.json'))
        if not files:
            return 'needs-script'
        if len(files) != 1:
            return 'invalid-script'
        authored = read(files[0])
        if authored.get('pathFile') != Path(target['source']).name or authored.get('title') != lesson['title']['de']:
            return 'invalid-script'
        coverage = authored.get('coverage', {})
        turns = authored.get('turns', [])
        pauses = authored.get('thinkingAfter', [])
        if (len(coverage.get('screens', [])) != len(lesson['screens'])
                or not coverage.get('cloze') or not coverage.get('compare') or not coverage.get('reflect')
                or not 20 <= len(turns) <= 100 or len(set(pauses)) < 2
                or any(not isinstance(n, int) or not 0 < n < len(turns) for n in pauses)
                or any(not isinstance(t, str) or not 8 <= len(t.split()) <= 45 or len(t) > 600 for t in turns)):
            return 'invalid-script'
    return 'script-ready'


def client(task, mode, log):
    env = dict(os.environ)
    env.pop('PODCAST_PRODUCTION_DIR', None)
    env.update(PODCAST_SERIES=task['series']['scope'], PODCAST_BEST_OF='8')
    with log.open('ab') as output:
        log.chmod(0o600)
        result = subprocess.run([sys.executable, str(REPO / 'scripts/produce-learning-podcasts.py'),
                                 mode, str(task['batch'])], env=env, cwd=REPO,
                                stdout=output, stderr=subprocess.STDOUT, timeout=480)
    return result.returncode == 0


def shared_retry_at(failure, now):
    """A full service queue blocks all new submissions, not just one batch."""
    if failure.get('status') != 429:
        return 0
    return max(now + 60, float(failure.get('retryAt', 0)))


def summary(task):
    folder = task['folder']
    status = read(folder / 'status.json', {})
    record = {'id': task['id'], 'paths': [p['id'] for p in task['targets']],
              'state': status.get('state', 'prepared'), 'phase': status.get('phase'),
              'completedCandidates': status.get('completed_candidates'),
              'totalCandidates': status.get('total_candidates')}
    finished = read(folder / 'review-finished.json', {})
    if finished:
        record['reviewExitCode'] = finished.get('exitCode')
        rows = read(folder / 'review.json', [])
        record['openReviewFlags'] = [r['turn'] for r in rows if r.get('needsReview')]
        record['state'] = ('needs-editorial-review' if finished.get('exitCode') == 0
                           else 'review-error')
    if all(p['status'] == 'published' for p in task['targets']):
        record['state'] = 'published'
    return record


def run(args):
    store = args.store.resolve()
    allowed = Path('/mnt/md3/spirit/bude-podcast-production').resolve()
    if not store.is_relative_to(allowed) or store == allowed:
        raise RuntimeError('Select a dedicated private rollout subdirectory')
    registry, tasks = inventory()
    wanted = load_selection(args.selection_manifest)
    tasks = select_tasks(tasks, wanted)
    if args.dry_run:
        print(json.dumps({'counts': registry['counts'],
                          'batches': [{'id': t['id'], 'readiness': readiness(t),
                                       'submitted': (t['folder'] / 'receipt.local.json').exists()} for t in tasks]},
                         ensure_ascii=False))
        return
    if not args.asr_python.is_file():
        raise RuntimeError('Independent ASR Python is missing; do not run an unreviewed production queue')
    store.mkdir(parents=True, exist_ok=True, mode=0o700)
    store.chmod(0o700)
    lock = (store / 'worker.lock').open('a')
    os.chmod(store / 'worker.lock', 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit('This rollout already has a worker; no duplicate started')
    reviews, delayed = {}, {}
    submission_retry_at = 0
    stopping = [False]
    signal.signal(signal.SIGTERM, lambda *_: stopping.__setitem__(0, True))
    signal.signal(signal.SIGINT, lambda *_: stopping.__setitem__(0, True))
    deadline = time.monotonic() + args.hours * 3600
    while (time.monotonic() < deadline and not stopping[0]) or reviews:
        try:
            registry, tasks = inventory()
            tasks = select_tasks(tasks, wanted)
        except (OSError, ValueError, KeyError, TypeError):
            save(store / 'registry-error.json', {'updatedAt': time.time(), 'state': 'retry-later',
                                                'message': 'Rollout registry unreadable; no new job submitted.'})
            time.sleep(45)
            continue
        now = time.time()
        for ident, (process, task) in list(reviews.items()):
            code = process.poll()
            if code is None:
                continue
            reviews.pop(ident)
            if code == 75:  # Another exact-folder review owns the advisory lock.
                attempts = read(task['folder'] / 'review-attempts.local.json', {}).get('attempts', 1)
                save(task['folder'] / 'review-attempts.local.json', {'attempts': max(0, attempts - 1)})
                delayed[ident] = now + 90
                continue
            save(task['folder'] / 'review-finished.json', {'exitCode': code, 'completedAt': now})
        rows, active = [], 0
        known = [t for t in tasks if (t['folder'] / 'receipt.local.json').exists()]
        for task in known:
            folder, ident = task['folder'], task['id']
            status = read(folder / 'status.json', {})
            try:
                if status.get('state') not in ('completed', 'failed', 'cancelled') and now >= delayed.get(ident, 0):
                    if not client(task, 'status', store / 'client.log'):
                        delayed[ident] = now + 120
                    status = read(folder / 'status.json', status)
                if status.get('state') not in ('completed', 'failed', 'cancelled'):
                    active += 1  # Unknown network status still occupies a slot.
                marker = read(folder / 'review-finished.json', {})
                if (status.get('state') == 'completed' and ident not in reviews
                        and len(reviews) < args.review_workers and now >= delayed.get(ident, 0)
                        and not stopping[0] and time.monotonic() < deadline):
                    attempts = read(folder / 'review-attempts.local.json', {}).get('attempts', 0)
                    if not marker or marker.get('exitCode') != 0 and attempts < 3:
                        if not client(task, 'download', store / 'client.log'):
                            delayed[ident] = now + 180
                        else:
                            env = dict(os.environ)
                            env.pop('PODCAST_PRODUCTION_DIR', None)
                            env['PODCAST_SERIES'] = task['series']['scope']
                            save(folder / 'review-attempts.local.json', {'attempts': attempts + 1, 'startedAt': now})
                            with (folder / 'review.log').open('ab') as log:
                                os.chmod(folder / 'review.log', 0o600)
                                process = subprocess.Popen(
                                    ['flock', '-n', '-E', '75', str(folder / 'review.lock'), str(args.asr_python),
                                     str(REPO / 'scripts/review-learning-podcasts.py'), str(task['batch']), '--final-audit'],
                                    cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT)
                            reviews[ident] = (process, task)
                rows.append(summary(task))
            except Exception as error:
                active += int(status.get('state') not in ('completed', 'failed', 'cancelled'))
                delayed[ident] = now + 180
                rows.append({'id': ident, 'state': 'retry-later', 'errorType': type(error).__name__})
        for task in tasks:
            folder, ident = task['folder'], task['id']
            if (folder / 'receipt.local.json').exists():
                continue
            ready = readiness(task)
            row = {'id': ident, 'state': ready, 'paths': [p['id'] for p in task['targets']]}
            if ready == 'script-ready' and active < args.queue_slots and now >= delayed.get(ident, 0) and now >= submission_retry_at and not stopping[0] and time.monotonic() < deadline:
                try:
                    if not (folder / 'episode.json').exists():
                        if not client(task, 'prepare', store / 'client.log'):
                            raise RuntimeError('Prepare failed')
                    failure = read(folder / 'submission-error.local.json', {})
                    if failure.get('status') == 429 and now < failure.get('retryAt', 0):
                        submission_retry_at = shared_retry_at(failure, now)
                        row['state'] = 'rate-limited'
                    else:
                        mode = 'recover' if (folder / 'submission.local.json').exists() else 'submit'
                        ok = client(task, mode, store / 'client.log')
                        if (folder / 'receipt.local.json').exists():
                            active += 1
                            row['state'] = 'submitted'
                        else:
                            delayed[ident] = now + (60 if ok else 180)
                            submission_retry_at = max(submission_retry_at, shared_retry_at(
                                read(folder / 'submission-error.local.json', {}), now))
                            row['state'] = 'rate-limited' if ok else 'submission-needs-check'
                except Exception as error:
                    delayed[ident] = now + 180
                    row.update(state='retry-later', errorType=type(error).__name__)
            rows.append(row)
        progress = {'updatedAt': time.time(), 'pid': os.getpid(), 'counts': registry['counts'],
                    'bestOf': 8, 'language': 'de', 'activeQueuedOrRunningBatches': active,
                    'selectedPaths': len(wanted) if wanted is not None else len(registry['paths']),
                    'submissionRetryAt': submission_retry_at or None,
                    'activeReviews': list(reviews), 'batches': rows,
                    'publication': 'Never automatic. Editorial review and public-browser verification required.',
                    'missingScripts': sum(p['status'] == 'needs-script' for p in registry['paths'])}
        save(store / 'progress.json', progress)
        print(json.dumps({k:progress[k] for k in ['updatedAt', 'counts', 'activeQueuedOrRunningBatches', 'activeReviews', 'missingScripts']}),
              flush=True)
        if args.once:
            stopping[0] = True
        if stopping[0] and not reviews:
            break
        time.sleep(45)
    save(store / 'worker-finished.json', {'completedAt': time.time(), 'reason': 'stopped' if stopping[0] else 'deadline'})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--store', type=Path, default=DEFAULT_STORE)
    parser.add_argument('--selection-manifest', type=Path, help='Optional explicit finite German Best-of-8 order')
    parser.add_argument('--hours', type=float, default=168)
    parser.add_argument('--queue-slots', type=int, choices=[1, 2, 3], default=2)
    parser.add_argument('--review-workers', type=int, choices=[1, 2], default=1)
    parser.add_argument('--asr-python', type=Path, default=Path(os.environ.get('PODCAST_ASR_PYTHON', '/nonexistent')))
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args()
    if not 0 < args.hours <= 168:
        parser.error('Run between zero and 168 hours, then explicitly resume if needed')
    run(args)
