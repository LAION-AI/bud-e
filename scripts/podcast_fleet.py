"""Private, restartable German podcast fleet. Completion is not editorial approval."""
import argparse
import email.utils
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

MAX_ATTEMPTS = 3
ACTIVE = ('queued', 'pending', 'running', 'processing')


def read(path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(path.name + '.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, 'w') as out:
        json.dump(value, out, ensure_ascii=False, indent=2)
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp, path)
    directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_new(path, data):
    """Publish a complete private file without ever replacing an existing one."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(prefix='.' + path.name + '.', suffix='.pending', dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, 'wb') as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.link(temporary, path)  # Atomic, fails if another file already exists.
        directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        os.unlink(temporary)


def request(base, path, data=None, headers=None, timeout=30):
    payload = json.dumps(data, ensure_ascii=False).encode() if data is not None else None
    hdr = {'Content-Type': 'application/json'} if payload is not None else {}
    hdr.update(headers or {})
    req = urllib.request.Request(base + path, data=payload, headers=hdr)
    # Never follow redirects: an Authorization header must not reach another host.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    with urllib.request.build_opener(NoRedirect).open(req, timeout=timeout) as response:
        return response.read()


def retry_after(value, now):
    try:
        return now + max(0, int(value))
    except (ValueError, TypeError):
        try:
            return max(now, email.utils.parsedate_to_datetime(value).timestamp())
        except (ValueError, TypeError, OverflowError):
            return now + 60


def validate_order(order):
    if order.get('version') != 1 or order.get('language') != 'de' or order.get('bestOf') != 8:
        raise ValueError('Only version 1 German Best-of-8 orders are allowed')
    servers = order.get('servers', [])
    if len(servers) != 2 or {s.get('id') for s in servers} != {'new', 'old'}:
        raise ValueError('Exactly the new and old servers are required')
    for s in servers:
        u = urllib.parse.urlsplit(s['base'])
        if u.scheme != 'https' or not u.hostname or u.username or u.password or u.query or u.fragment or s['base'].endswith('/'):
            raise ValueError('Invalid exact HTTPS base')
        if not isinstance(s.get('initialWeight'), (int, float)) or s['initialWeight'] <= 0:
            raise ValueError('Invalid weight')
    if len({s['base'] for s in servers}) != 2:
        raise ValueError('Server bases must differ')
    ids, folders = set(), set()
    for task in order.get('tasks', []):
        ident = task.get('id', '')
        folder = task.get('batchFolder', '')
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,100}', ident) or ident in ids:
            raise ValueError('Unsafe or duplicate task ID')
        if task.get('kind') not in ('lesson', 'retake') or not Path(folder).is_absolute() or folder in folders:
            raise ValueError('Invalid task kind or duplicate/nonabsolute folder')
        if 'preferredServer' in task and task['preferredServer'] not in ('new', 'old'):
            raise ValueError('Invalid preferred server')
        if not re.fullmatch(r'[0-9a-f]{64}', task.get('episodeSha256', '')):
            raise ValueError('Invalid episode SHA256')
        ids.add(ident); folders.add(folder)


def endpoint_overrides(work, servers):
    """Operator-approved tunnel changes, separate from immutable job provenance.

    Receipts keep the logical base from their original order. Only transport
    changes; cookies, tokens, idempotency keys and the shared rate ledger do not.
    Never discover an authenticated endpoint from a redirect or a job response.
    """
    path = Path(work) / 'endpoints.local.json'
    if not path.exists():
        return {}
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
        raise ValueError('Endpoint configuration must be a private regular file')
    data = read(path)
    if (not isinstance(data, dict) or data.get('version') != 1 or
            not isinstance(data.get('servers'), dict) or set(data['servers']) - set(servers)):
        raise ValueError('Invalid endpoint configuration')
    result = {}
    for ident, entry in data['servers'].items():
        if (not isinstance(entry, dict) or entry.get('originalBase') != servers[ident]['base'] or
                entry.get('approvedBy') != 'user' or not entry.get('verifiedJobId')):
            raise ValueError('Endpoint change lacks explicit original-server binding')
        endpoint = entry.get('endpoint', '')
        u = urllib.parse.urlsplit(endpoint)
        if (u.scheme != 'https' or not u.hostname or u.username or u.password or
                u.query or u.fragment or endpoint.endswith('/')):
            raise ValueError('Invalid approved HTTPS endpoint')
        result[ident] = endpoint
    effective = [result.get(ident, server['base']) for ident, server in servers.items()]
    if len(set(effective)) != len(effective):
        raise ValueError('Logical servers must have distinct endpoints')
    return result


def inspect_server(server):
    base = server['base']
    health = json.loads(request(base, '/health'))
    spec = json.loads(request(base, '/openapi.json'))
    voices = json.loads(request(base, '/v1/voices'))
    required = ('/v1/jobs', '/v1/jobs/{job}', '/v1/jobs/{job}/audio', '/v1/jobs/{job}/report', '/v1/validate')
    if (health.get('status') != 'ok' or not health.get('assets_ready') or
            not isinstance(health.get('max_queue'), int) or health['max_queue'] < 1 or
            any(p not in spec.get('paths', {}) for p in required) or
            not {'reference_s1', 'reference_s2'} <= {v.get('id') for v in voices.get('voices', [])}):
        raise ValueError('Health, API contract or voices incompatible')
    return health


def queue_depth(health):
    jobs = health.get('jobs', {})
    if not isinstance(jobs, dict) or any(not isinstance(v, int) or v < 0 for v in jobs.values()):
        raise ValueError('Invalid health queue')
    return sum(jobs.get(k, 0) for k in ACTIVE)


def observed_capacity(samples):
    """Total completed work per occupied wall-clock second, including overlap."""
    valid = [s for s in samples if s['cost'] > 0 and s['end'] > s['start']]
    if len(valid) < 2:
        return None
    events = sorted([(s['start'], 1) for s in valid] + [(s['end'], -1) for s in valid])
    active = 0; occupied = 0; maximum = 0; previous = events[0][0]
    for at, change in events:
        if active:
            occupied += at - previous
        active += change
        maximum = max(maximum, active)
        previous = at
    return {'costPerSecond': sum(s['cost'] for s in valid) / occupied,
            'samples': len(valid), 'occupiedSeconds': occupied, 'maxObservedConcurrent': maximum}


def choose_server(servers, health, history, now, cost=1):
    candidates = []
    for s in servers:
        h = health.get(s['id'])
        recent = [t for t in history.get(s['id'], []) if now - 3600 < t <= now]
        if not h or queue_depth(h) >= h['max_queue'] or len(recent) >= 6:
            continue
        # Weighted fair allocation; observed completions influence the weight only
        # after both endpoints have delivered measurable completions.
        weight = s['initialWeight']
        samples = history.get('capacitySamples', {})
        capacities = {x['id']: observed_capacity(list(samples.get(x['id'], {}).values())) for x in servers}
        if len(servers) == 2 and all(capacities[x['id']] for x in servers):
            rates = {x['id']: capacities[x['id']]['costPerSecond'] for x in servers}
            weight = max(0.1, rates[s['id']] / sum(rates.values()))
        assigned = sum((x.get('cost', 1) if isinstance(x, dict) else 1) for x in history.get('assignments', []) if (x.get('server') if isinstance(x, dict) else x) == s['id'])
        candidates.append(((assigned + cost) / weight, queue_depth(h) / h['max_queue'], s))
    return min(candidates, key=lambda x: (x[0], x[1]))[2] if candidates else None


class Fleet:
    def __init__(self, work):
        self.work = Path(work)
        self.order = read(self.work / 'order.json')
        validate_order(self.order)
        self.servers = {s['id']: s for s in self.order['servers']}
        self.endpoints = endpoint_overrides(self.work, self.servers)
        priority_path = self.work / 'priority.local.json'
        self.priority = {}
        if priority_path.exists():
            if priority_path.is_symlink() or priority_path.stat().st_mode & 0o077:
                raise ValueError('Priority configuration must be private')
            priority = read(priority_path)
            ids = priority.get('tasks') if isinstance(priority, dict) else None
            known = {task['id'] for task in self.order['tasks']}
            if (not isinstance(priority, dict) or priority.get('version') != 1 or not isinstance(ids, list) or
                    any(not isinstance(ident, str) or ident not in known for ident in ids) or
                    len(set(ids)) != len(ids)):
                raise ValueError('Invalid dispatch priority')
            self.priority = {ident: index for index, ident in enumerate(ids)}
        self.history_path = self.work / 'state' / 'submission.json'
        self.history = read(self.history_path, {})

    def endpoint(self, server):
        return self.endpoints.get(server['id'], server['base'])

    def request(self, server, path, *args, **kwargs):
        return request(self.endpoint(server), path, *args, **kwargs)

    def inspect(self, server):
        return inspect_server({**server, 'base': self.endpoint(server)})

    def dispatch_tasks(self):
        # Preserve the immutable logical order and every receipt. Only select
        # which unsubmitted job receives the next normal rate/queue slot.
        return sorted(self.order['tasks'], key=lambda task: self.priority.get(task['id'], len(self.priority)))

    def taskdir(self, task):
        return self.work / 'tasks' / task['id']

    def check_task(self, task):
        folder = Path(task['batchFolder'])
        if not folder.is_dir() or folder.stat().st_mode & 0o077:
            raise ValueError('Batch folder must exist and be private')
        if digest(folder / 'episode.json') != task['episodeSha256']:
            raise ValueError('Episode SHA changed')
        episode = read(folder / 'episode.json')
        if episode.get('language') != 'de' or episode.get('options', {}).get('best_of') != 8:
            raise ValueError('Episode must be German Best-of-8')
        if not isinstance(read(folder / 'mapping.json'), list):
            raise ValueError('Invalid mapping')
        return episode

    def submit(self, task, server, episode, now):
        directory = self.taskdir(task)
        pending_path = directory / 'submission.local.json'
        pending = read(pending_path)
        if pending:
            if pending['base'] != server['base'] or pending['digest'] != task['episodeSha256']:
                raise ValueError('Submission endpoint or digest changed')
            # A confirmed 429 is a safe, temporary rejection, not an uncertain
            # submission. Keep the same identity and resume after Retry-After;
            # do not permanently exhaust retries while the provider is busy.
            if ((pending.get('attempts', 0) >= MAX_ATTEMPTS and pending.get('state') != 'rate-limited') or
                    now < pending.get('retryAt', 0)):
                return
        else:
            if any((Path(task['batchFolder']) / name).exists() for name in ('receipt.local.json', 'submission.local.json', 'original.mp3', 'report.json', 'abandoned.local.json')):
                raise ValueError('Batch already has production artifacts')
            json.loads(self.request(server, '/v1/validate', episode))
            pending = {'base': server['base'], 'server': server['id'], 'digest': task['episodeSha256'],
                       'cookie': 'podcast_client=' + secrets.token_urlsafe(32),
                       'idempotencyKey': 'fleet-' + secrets.token_hex(24), 'attempts': 0}
        # Health may have changed while other jobs were polled or validated.
        health = self.inspect(server)
        if queue_depth(health) >= health['max_queue']:
            raise ValueError('Server queue full')
        if len([t for t in self.history.get(server['id'], []) if now - 3600 < t <= now]) >= 6 or now < self.history.get('blockedUntil', {}).get(server['id'], 0):
            raise ValueError('Server rate budget unavailable')
        if not pending['attempts']:
            cost = sum(len(t.get('text', '').split()) for t in episode.get('turns', []) if t.get('type') == 'speech') * 8
            self.history.setdefault('assignments', []).append({'server': server['id'], 'cost': max(1, cost)})
        pending['attempts'] += 1
        pending['state'] = 'uncertain'
        pending['retryAt'] = now + 60
        # Both records must be durable before POST; crash can only reduce capacity.
        self.history.setdefault(server['id'], []).append(now)
        save(self.history_path, self.history)
        save(pending_path, pending)
        try:
            result = json.loads(self.request(server, '/v1/jobs', episode,
                {'Cookie': pending['cookie'], 'Idempotency-Key': pending['idempotencyKey']}, timeout=90))
            if not re.fullmatch(r'[A-Za-z0-9_-]+', result.get('job_id', '')) or not isinstance(result.get('job_token'), str) or not result['job_token']:
                raise ValueError('Invalid receipt; outcome uncertain')
            save(directory / 'receipt.local.json', {**result, 'base': server['base'],
                'transportBase': self.endpoint(server), 'server': server['id'],
                'digest': task['episodeSha256'], 'submittedAt': now})
            pending['state'] = 'submitted'
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                pending['state'] = 'rate-limited'
                pending['retryAt'] = retry_after(exc.headers.get('Retry-After'), now)
                self.history.setdefault('blockedUntil', {})[server['id']] = pending['retryAt']
                save(self.history_path, self.history)
            elif 400 <= exc.code < 500:
                pending['state'] = 'blocked'
            else:
                pending['state'] = 'uncertain'
        except (OSError, ValueError, json.JSONDecodeError):
            pending['state'] = 'uncertain'
        save(pending_path, pending)

    def poll(self, task, receipt, now):
        directory = self.taskdir(task)
        server = self.servers.get(receipt['server'])
        if not server or receipt['base'] != server['base'] or receipt['digest'] != task['episodeSha256']:
            raise ValueError('Receipt endpoint or digest mismatch')
        job = receipt['job_id']
        if not re.fullmatch(r'[A-Za-z0-9_-]+', job):
            raise ValueError('Invalid job ID')
        path = '/v1/jobs/' + job
        headers = {'Authorization': 'Bearer ' + receipt['job_token']}
        status = json.loads(self.request(server, path, headers=headers))
        save(directory / 'status.json', status)
        if status.get('state') != 'completed':
            return status.get('state', 'unknown')
        audio = directory / 'original.mp3'
        report = directory / 'report.json'
        if not audio.exists():
            data = self.request(server, path + '/audio', headers=headers, timeout=300)
            if len(data) < 128 or not (data.startswith(b'ID3') or (data[0] == 0xff and data[1] & 0xe0 == 0xe0)):
                raise ValueError('Invalid MP3 output')
            atomic_new(audio, data)
        if not report.exists():
            data = json.loads(self.request(server, path + '/report', headers=headers, timeout=120))
            if not isinstance(data, dict) or not data:
                raise ValueError('Invalid report')
            save(report, data)
        folder = Path(task['batchFolder'])
        foreign_receipt = read(folder / 'receipt.local.json')
        if foreign_receipt and (foreign_receipt.get('base') != receipt['base'] or foreign_receipt.get('job_id') != receipt['job_id'] or foreign_receipt.get('job_token') != receipt['job_token']):
            raise ValueError('Batch receipt belongs to another job')
        intent_path = directory / 'materialization.local.json'
        intent = {'audioSha256': digest(audio), 'reportSha256': digest(report), 'base': receipt['base'], 'job_id': job}
        prior_intent = read(intent_path)
        if prior_intent and prior_intent != intent:
            raise ValueError('Materialization identity changed')
        if not prior_intent:
            if any((folder / name).exists() for name in ('original.mp3', 'report.json')):
                raise ValueError('Batch contains foreign production artifacts')
            save(intent_path, intent)
        # The intent precedes both exclusive publications, allowing recovery.
        for source, name in ((audio, 'original.mp3'), (report, 'report.json')):
            target = folder / name
            if target.exists():
                if digest(target) != digest(source):
                    raise ValueError('Batch contains different production artifacts')
            else:
                atomic_new(target, source.read_bytes())
        save(directory / 'materialized.json', {'audioSha256': digest(audio), 'reportSha256': digest(report)})
        start, end = status.get('created_at'), status.get('updated_at')
        if (isinstance(start, (int, float)) and not isinstance(start, bool) and
                isinstance(end, (int, float)) and not isinstance(end, bool) and 0 < start < end <= now + 60):
            episode = read(folder / 'episode.json')
            cost = max(1, sum(len(t.get('text', '').split()) for t in episode.get('turns', []) if t.get('type') == 'speech') * 8)
            samples = self.history.setdefault('capacitySamples', {}).setdefault(receipt['server'], {})
            sample = {'start': start, 'end': end, 'cost': cost}
            if samples.get(job) != sample:
                samples[job] = sample
                save(self.history_path, self.history)
        if not (directory / 'counted.json').exists():
            counts = self.history.setdefault('completed', {})
            counts[receipt['server']] = counts.get(receipt['server'], 0) + 1
            worker_seconds = status.get('worker_seconds') or status.get('elapsed_seconds')
            if isinstance(worker_seconds, (int, float)) and not isinstance(worker_seconds, bool) and worker_seconds > 0:
                episode = read(folder / 'episode.json')
                cost = max(1, sum(len(t.get('text', '').split()) for t in episode.get('turns', []) if t.get('type') == 'speech') * 8)
                speed = self.history.setdefault('throughput', {}).setdefault(receipt['server'], {'cost': 0, 'seconds': 0})
                speed['cost'] += cost
                speed['seconds'] += worker_seconds
            save(self.history_path, self.history)
            save(directory / 'counted.json', {'at': now})
        return 'completed'

    def completed_local(self, task, receipt):
        """Reuse a fully materialized completion without repeatedly polling it."""
        directory = self.taskdir(task)
        manifest = read(directory / 'materialized.json')
        status = read(directory / 'status.json', {})
        if not manifest or not (directory / 'counted.json').is_file() or status.get('state') != 'completed':
            return False
        server = self.servers.get(receipt.get('server'))
        if not server or receipt.get('base') != server['base'] or receipt.get('digest') != task['episodeSha256']:
            raise ValueError('Completed receipt endpoint or digest mismatch')
        intent = read(directory / 'materialization.local.json', {})
        if (intent.get('base') != receipt['base'] or intent.get('job_id') != receipt.get('job_id') or
                intent.get('audioSha256') != manifest.get('audioSha256') or
                intent.get('reportSha256') != manifest.get('reportSha256')):
            raise ValueError('Completed materialization identity changed')
        batch = Path(task['batchFolder'])
        for filename, key in (('original.mp3', 'audioSha256'), ('report.json', 'reportSha256')):
            expected = manifest.get(key)
            if not expected or digest(directory / filename) != expected or digest(batch / filename) != expected:
                raise ValueError('Completed local evidence changed')
        return True

    def tick(self):
        now = time.time(); health = {}; errors = {}; rows = []
        for ident, server in self.servers.items():
            try:
                observed = self.inspect(server)
                queue_depth(observed)
                health[ident] = observed
            except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
                errors[ident] = type(exc).__name__
        for task in self.dispatch_tasks():
            directory = self.taskdir(task)
            receipt = read(directory / 'receipt.local.json')
            pending = read(directory / 'submission.local.json')
            row = {'id': task['id'], 'state': 'waiting'}
            try:
                episode = self.check_task(task)
                if not receipt and not pending and (Path(task['batchFolder']) / 'receipt.local.json').exists():
                    batch = Path(task['batchFolder'])
                    existing = read(batch / 'receipt.local.json')
                    submission = read(batch / 'submission.local.json', {})
                    server = next((s for s in self.servers.values() if s['base'] == existing.get('base')), None)
                    if not server or submission.get('base') != server['base'] or submission.get('digest') != task['episodeSha256'] or not existing.get('job_id') or not existing.get('job_token'):
                        raise ValueError('Existing receipt cannot be safely bound to episode and endpoint')
                    # A foreign client has no shared rate ledger; count its job
                    # conservatively from import time, before recording the import.
                    self.history.setdefault(server['id'], []).append(now)
                    cost = max(1, sum(len(t.get('text', '').split()) for t in episode.get('turns', []) if t.get('type') == 'speech') * 8)
                    self.history.setdefault('assignments', []).append({'server': server['id'], 'cost': cost})
                    save(self.history_path, self.history)
                    submitted_at = min(now, (batch / 'receipt.local.json').stat().st_mtime, (batch / 'submission.local.json').stat().st_mtime)
                    receipt = {**existing, 'server': server['id'], 'digest': task['episodeSha256'], 'submittedAt': submitted_at}
                    save(directory / 'receipt.local.json', receipt)
                if receipt:
                    row['server'] = receipt['server']
                    row['state'] = 'completed' if self.completed_local(task, receipt) else self.poll(task, receipt, now)
                    if row['state'] == 'completed':
                        job_status = read(directory / 'status.json', {})
                        row['runtimeSeconds'] = job_status.get('elapsed_seconds', job_status.get('worker_seconds'))
                    elif receipt.get('submittedAt'):
                        row['runtimeSeconds'] = max(0, now - receipt['submittedAt'])
                elif pending:
                    row['server'] = pending['server']; row['state'] = pending['state']
                    server = self.servers.get(pending['server'])
                    if not server or server['base'] != pending['base']:
                        raise ValueError('Pending endpoint mismatch')
                    if pending['state'] != 'blocked' and (pending['attempts'] < MAX_ATTEMPTS or pending['state'] == 'rate-limited') and now >= pending.get('retryAt', 0) and server['id'] in health and len([t for t in self.history.get(server['id'], []) if now - 3600 < t <= now]) < 6 and queue_depth(health[server['id']]) < health[server['id']]['max_queue'] and now >= self.history.get('blockedUntil', {}).get(server['id'], 0):
                        self.submit(task, server, episode, now)
                        row['state'] = read(directory / 'submission.local.json')['state']
                else:
                    eligible = [s for s in self.servers.values() if now >= self.history.get('blockedUntil', {}).get(s['id'], 0)]
                    if task.get('preferredServer'):
                        eligible = [s for s in eligible if s['id'] == task['preferredServer']]
                    cost = max(1, sum(len(t.get('text', '').split()) for t in episode.get('turns', []) if t.get('type') == 'speech') * 8)
                    server = choose_server(eligible, health, self.history, now, cost)
                    if server:
                        self.submit(task, server, episode, now)
                        row.update(server=server['id'], state=read(directory / 'submission.local.json')['state'])
                        health[server['id']]['jobs']['pending'] = health[server['id']]['jobs'].get('pending', 0) + 1
            except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
                row.update(state='blocked', error=str(exc)[:200])
            rows.append(row)
        summary = {'updatedAt': now, 'servers': {k: {'endpoint': self.endpoint(self.servers[k]), 'queue': queue_depth(v), 'maxQueue': v['max_queue'], 'jobs': v['jobs'], 'observedCapacity': observed_capacity(list(self.history.get('capacitySamples', {}).get(k, {}).values()))} for k, v in health.items()}, 'serverErrors': errors,
                   'tasks': rows, 'completed': sum(r['state'] == 'completed' for r in rows), 'total': len(rows), 'etaSeconds': None}
        save(self.work / 'status.json', summary)
        return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', required=True)
    parser.add_argument('mode', choices=('tick', 'watch', 'status'))
    args = parser.parse_args()
    work = Path(args.work)
    if not work.is_absolute() or not work.is_dir() or work.stat().st_mode & 0o077:
        parser.error('work must be an existing absolute private directory')
    if args.mode == 'status':
        print(json.dumps(read(work / 'status.json', {}), ensure_ascii=False, indent=2)); return
    fd = os.open(work / '.fleet.lock', os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        while True:
            print(json.dumps(Fleet(work).tick(), ensure_ascii=False), flush=True)
            if args.mode == 'tick': break
            time.sleep(60)


if __name__ == '__main__':
    main()
