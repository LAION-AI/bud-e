"""Bounded, resumable private fleet retake review; never adopt or publish."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time

PRIVATE = Path('/mnt/md3/spirit/bude-podcast-production')
CLEANUP = PRIVATE / 'audio-cleanup-20261115'
PYTHON = CLEANUP / 'venv/bin/python'
# Reviews bind against the immutable pre-adoption inventory. The working
# inventory changes as retakes are adopted; using it would make old approved
# revisions fail on re-review and could silently change their comparison base.
INVENTORY = CLEANUP / 'inventory-before-fleet-adoption.json'
INVENTORY_SHA256 = '03f7ddc52f9ef7bd7762e22d9dde78474f6bca23737f3e205114aa8c5f23a7c7'
PARAKEET = CLEANUP / 'parakeet-int8'
WHISPER = Path('/var/lib/bude-podcast-production/atommodell-20261109/asr-model/models--Systran--faster-whisper-small/snapshots/536b0662742c02347bc0e980a01041f333bce120')
REVIEWER = Path(__file__).resolve().parent / 'review-fleet-podcasts.py'
GLOBAL_LOCK = PRIVATE / '.fleet-retake-review.lock'
MAX_ATTEMPTS = 3


def read(path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def save(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.pending')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, 'w') as out:
        json.dump(value, out, ensure_ascii=False, indent=2)
        out.flush(); os.fsync(out.fileno())
    os.replace(temporary, path)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for part in iter(lambda: f.read(1024 * 1024), b''):
            h.update(part)
    return h.hexdigest()


def fingerprint(batch):
    components = {name: digest(batch / name) for name in ('episode.json', 'mapping.json', 'original.mp3', 'report.json')}
    components['reviewer'] = digest(REVIEWER)
    return hashlib.sha256(json.dumps(components, sort_keys=True).encode()).hexdigest()


def global_review_busy():
    fd = os.open(GLOBAL_LOCK, os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, 'a') as lock:
        try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: return True
        fcntl.flock(lock, fcntl.LOCK_UN)
    return False


def review_process_alive(pid):
    if type(pid) is not int or pid <= 0:
        return False
    try:
        proc = Path('/proc') / str(pid)
        command = (proc / 'cmdline').read_bytes().split(b'\0')
        state = (proc / 'stat').read_text().rsplit(')', 1)[1].strip().split()[0]
        return state != 'Z' and str(REVIEWER).encode() in command
    except (OSError, IndexError):
        return False


def output_results(log, batch):
    lines = log.read_text().splitlines()
    payload = json.loads(lines[-1])
    output = Path(payload['output']).resolve(strict=True)
    parent = (batch / 'private-reviews').resolve(strict=True)
    if not output.is_relative_to(parent) or output == parent:
        raise ValueError('Reviewer output outside batch review directory')
    results_path = output / 'results.json'
    results = read(results_path)['results']
    if not isinstance(results, list) or not results or any(type(x.get('passed')) is not bool for x in results):
        raise ValueError('Invalid review results')
    passed = sum(x['passed'] for x in results)
    if payload.get('passed') != passed or payload.get('total') != len(results):
        raise ValueError('Review summary and results differ')
    return str(results_path), passed, len(results) - passed


class Watcher:
    def __init__(self, work):
        self.work = Path(work)
        self.child = None
        self.active = None

    def statepath(self, ident):
        return self.work / 'tasks' / ident / 'review-state.json'

    def finish(self, task, state, now, returncode):
        batch = Path(task['batchFolder'])
        try:
            if returncode not in (0, None): raise ValueError('Reviewer process failed')
            result, passed, held = output_results(Path(state['stdoutPath']), batch)
            if fingerprint(batch) != state['fingerprint']:
                raise ValueError('Review inputs changed during review')
            state.update(phase='reviewed', outputPath=result, passed=passed, held=held, exitCode=returncode, finishedAt=now)
            state.pop('retryAt', None)
        except (OSError, ValueError, KeyError, TypeError, IndexError, json.JSONDecodeError):
            state.update(phase='process-error', exitCode=returncode, finishedAt=now,
                         retryAt=now + 60 * (2 ** (state['attempts'] - 1)))
        save(self.statepath(task['id']), state)

    def launch(self, task, state, fp, now):
        directory = self.statepath(task['id']).parent
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        attempts = state.get('attempts', 0) + 1
        log = directory / ('review-%s-attempt-%d.stdout' % (fp, attempts))
        err = directory / ('review-%s-attempt-%d.stderr' % (fp, attempts))
        state = {'fingerprint': fp, 'phase': 'running', 'attempts': attempts,
                 'startedAt': now, 'stdoutPath': str(log)}
        # Persist intent first. On restart, a held helper lock means wait; once
        # released, a valid durable stdout/results pair recovers completion.
        save(self.statepath(task['id']), state)
        args = [str(PYTHON), str(REVIEWER), task['batchFolder'], '--inventory', str(INVENTORY),
                '--materialized', str(directory / 'materialized.json'), '--whisper-model', str(WHISPER),
                '--parakeet-model', str(PARAKEET)]
        try:
            fdout = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                fderr = os.open(err, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except BaseException:
                os.close(fdout); raise
            with os.fdopen(fdout, 'wb') as stdout, os.fdopen(fderr, 'wb') as stderr:
                self.child = subprocess.Popen(args, stdout=stdout, stderr=stderr, stdin=subprocess.DEVNULL, close_fds=True)
            self.active = task['id']
            state['pid'] = self.child.pid
            save(self.statepath(task['id']), state)
        except OSError:
            self.finish(task, state, now, -1)

    def tick(self):
        now = time.time()
        order = read(self.work / 'order.json')
        fleet_status = read(self.work / 'status.json', {})
        states = {r['id']: r.get('state') for r in fleet_status.get('tasks', [])}
        rows = []
        running = False
        # Prevent an early task launching before a later running task is visited.
        reserved = any(read(self.statepath(t['id']), {}).get('phase') == 'running' for t in order['tasks']
                       if t.get('kind') == 'retake' and t.get('reviewKind') != 'lesson-turn-retake'
                       and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,100}', t['id']))
        for task in order['tasks']:
            ident = task['id']
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,100}', ident):
                raise ValueError('Unsafe task ID')
            if task.get('kind') != 'retake':
                rows.append({'id': ident, 'phase': 'unsupported-kind'})
                continue
            if task.get('reviewKind') == 'lesson-turn-retake':
                rows.append({'id': ident, 'phase': 'lesson-retake-excluded'})
                continue
            state = read(self.statepath(ident), {})
            if state.get('phase') == 'running':
                if self.active == ident and self.child is not None:
                    code = self.child.poll()
                    if code is None:
                        running = True
                    else:
                        self.finish(task, state, now, code)
                        state = read(self.statepath(ident)); self.child = None; self.active = None
                        reserved = False
                elif review_process_alive(state.get('pid')) or global_review_busy():
                    running = True
                else:
                    self.finish(task, state, now, None)
                    state = read(self.statepath(ident))
                    reserved = False
            row = {'id': ident, 'phase': state.get('phase', 'waiting')}
            if states.get(ident) == 'completed' and (self.statepath(ident).parent / 'materialized.json').is_file():
                try:
                    fp = fingerprint(Path(task['batchFolder']))
                    if state.get('fingerprint') != fp:
                        state = {}; row['phase'] = 'ready'
                    elif state.get('phase') == 'process-error' and state.get('attempts', 0) >= MAX_ATTEMPTS:
                        row['phase'] = 'failed'
                    elif state.get('phase') == 'process-error':
                        row['phase'] = 'backoff'
                    elif not state:
                        row['phase'] = 'ready'
                    if state.get('phase') == 'reviewed':
                        row.update(passed=state['passed'], held=state['held'], outputPath=state['outputPath'])
                    if row['phase'] in ('ready', 'backoff') and not running and not reserved and now >= state.get('retryAt', 0) and not global_review_busy():
                        self.launch(task, state, fp, now)
                        state = read(self.statepath(ident))
                        row['phase'] = state['phase']
                        running = state['phase'] == 'running'
                except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
                    row['phase'] = 'input-error'
            rows.append(row)
        summary = {'updatedAt': now, 'batchReviewed': sum(x['phase'] == 'reviewed' for x in rows),
                   'retakesPassed': sum(x.get('passed', 0) for x in rows), 'retakesHeld': sum(x.get('held', 0) for x in rows),
                   'running': running, 'tasks': rows}
        save(self.work / 'review-status.json', summary)
        return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--work', type=Path, required=True)
    p.add_argument('--hours', type=float, default=168)
    p.add_argument('--interval', type=float, default=10)
    p.add_argument('mode', choices=['tick', 'watch', 'status'])
    args = p.parse_args()
    if not args.work.is_absolute() or not args.work.is_dir() or args.work.stat().st_mode & 0o077:
        p.error('work must be an existing private absolute directory')
    if not 0 < args.hours <= 168: p.error('hours must be greater than zero and at most 168')
    if not 5 <= args.interval <= 60: p.error('interval must be between 5 and 60 seconds')
    if args.mode == 'status':
        print(json.dumps(read(args.work / 'review-status.json', {}), ensure_ascii=False)); return
    if not INVENTORY.is_file() or digest(INVENTORY) != INVENTORY_SHA256:
        p.error('Immutable original inventory is missing or changed')
    fd = os.open(args.work / '.review-watcher.lock', os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        watcher = Watcher(args.work)
        deadline = time.monotonic() + args.hours * 3600
        while True:
            print(json.dumps(watcher.tick(), ensure_ascii=False), flush=True)
            if args.mode == 'tick' or time.monotonic() >= deadline: break
            time.sleep(min(args.interval, max(0, deadline - time.monotonic())))


if __name__ == '__main__': main()
