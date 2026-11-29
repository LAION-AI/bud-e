"""Offline, serial bootstrap for already completed lesson diagnostics; no submission.

Every source is explicitly listed and SHA-pinned. Order and receipt snapshots
are reconstructed NOW, not evidence of past authorization. Run one tick per
invocation. The existing watcher holds review results and never publishes.
"""
import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import sys
import uuid

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('serial_lesson_watcher', HERE/'watch-podcast-lesson-reviews.py')
watch = importlib.util.module_from_spec(spec); spec.loader.exec_module(watch)
binding = watch.binding_tool
PRIVATE = watch.PRIVATE


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def canonical(value):
    return binding.canonical(value)


def private_file(path):
    path = Path(path)
    if (not path.is_absolute() or path.is_symlink() or not path.is_file() or
            not path.resolve().is_relative_to(PRIVATE) or path.stat().st_mode & 0o077 or
            path.parent.stat().st_mode & 0o077):
        raise ValueError('Unsafe private input')
    return path


def pinned(value):
    if not isinstance(value, dict) or set(value) != {'path', 'sha256'}:
        raise ValueError('Explicit input path and SHA required')
    path = private_file(value['path'])
    if not re.fullmatch(r'[0-9a-f]{64}', str(value['sha256'])) or digest(path) != value['sha256']:
        raise ValueError('Input hash mismatch')
    return path


def identify(entry, work, order):
    """Validate a proposal against its actual pre-proposal baseline and current order."""
    required = {'preparation', 'selection', 'proposal'}
    if not required.issubset(entry) or set(entry) - required - {'proposalOrderSnapshot'}:
        raise ValueError('Unexpected entry fields')
    prep_path, selection_path, proposal_path = (pinned(entry[k]) for k in ('preparation', 'selection', 'proposal'))
    prep, selection, proposal = (watch.read(x) for x in (prep_path, selection_path, proposal_path))
    if 'proposalOrderSnapshot' in entry:
        baseline_path = pinned(entry['proposalOrderSnapshot'])
        baseline_sha = digest(baseline_path)
        old = watch.read(baseline_path)
        baseline_bytes = baseline_path.read_bytes()
        baseline_kind = 'supplied-pinned-snapshot'
    else:
        raw_order = private_file(Path(work)/'order.json').read_bytes()
        if canonical(json.loads(raw_order)) != canonical(order):
            raise ValueError('Order changed before baseline reconstruction')
        old, baseline_bytes = reconstruct_proposal_baseline(order, proposal, raw_order)
        baseline_sha = hashlib.sha256(baseline_bytes).hexdigest()
        baseline_kind = 'hash-consistent-reconstruction-now'
    if (proposal.get('schema') != 'new-lesson-fleet-patch-proposal-v1' or proposal.get('applied') is not False or
            proposal.get('preparationSha256') != digest(prep_path) or proposal.get('orderSha256') != baseline_sha):
        raise ValueError('Proposal binding mismatch')
    binding.fleet.validate_order(old); binding.fleet.validate_order(order)
    if (len(order['tasks']) < len(old['tasks']) or canonical(order['tasks'][:len(old['tasks'])]) != canonical(old['tasks']) or
            canonical({k:v for k,v in order.items() if k != 'tasks'}) != canonical({k:v for k,v in old.items() if k != 'tasks'})):
        raise ValueError('Current order does not extend proposal baseline')
    if not isinstance(prep.get('batches'), list) or not isinstance(selection.get('paths'), list):
        raise ValueError('Invalid preparation or selection')
    proposed = proposal.get('tasks'); evidence = proposal.get('evidence')
    if not isinstance(proposed, list) or not isinstance(evidence, list) or len(proposed) != len(evidence):
        raise ValueError('Invalid proposal tasks')
    start = len(old['tasks'])
    if not proposed or canonical(order['tasks'][start:start+len(proposed)]) != canonical(proposed):
        raise ValueError('Proposal tasks do not form exact contiguous block after baseline')
    result = []
    for task, ev in zip(proposed, evidence):
        if not isinstance(task, dict) or task.get('kind') != 'lesson' or task.get('reviewKind') is not None:
            raise ValueError('Only original lessons allowed')
        matches = [x for x in order['tasks'] if x.get('id') == task.get('id')]
        rows = [x for x in prep['batches'] if x.get('id') == ev.get('lessonId')]
        choices = [x for x in selection['paths'] if x.get('id') == ev.get('lessonId')]
        if (len(matches) != 1 or matches[0] != task or len(rows) != 1 or len(choices) != 1 or
                ev.get('id') != task.get('id') or rows[0].get('batchFolder') != task.get('batchFolder') or
                rows[0].get('episodeSha256') != task.get('episodeSha256') or
                rows[0].get('reviewArtifactSha256') != ev.get('reviewArtifactSha256')):
            raise ValueError('Proposal, order and selection disagree')
        result.append((task['id'], prep_path, selection_path, baseline_bytes, baseline_kind))
    return result


def compact_task_prefix(raw_order, old):
    """Preserve live task formatting; validate the reconstructed full JSON."""
    text = raw_order.decode('utf-8')
    marker = '"tasks": ['
    if text.count(marker) != 1: raise ValueError('Ambiguous task array formatting')
    begin = text.index(marker) + len(marker)
    decoder = json.JSONDecoder(); pos = begin; spans = []
    while True:
        while pos < len(text) and text[pos].isspace(): pos += 1
        if pos >= len(text): raise ValueError('Unterminated task array')
        if text[pos] == ']': break
        if spans:
            if text[pos] != ',': raise ValueError('Unexpected task separator')
            pos += 1
            while pos < len(text) and text[pos].isspace(): pos += 1
        start = pos
        item, pos = decoder.raw_decode(text, pos)
        if not isinstance(item, dict): raise ValueError('Invalid task entry')
        spans.append((start, pos))
    count = len(old['tasks'])
    if count > len(spans): raise ValueError('Invalid prefix length')
    # Preserve the original indentation immediately before the closing bracket.
    close_space = text[spans[-1][1]:pos] if spans else text[begin:pos]
    if close_space.strip(): raise ValueError('Unexpected task suffix')
    cut = spans[count-1][1] if count else begin
    candidate = (text[:cut] + close_space + text[pos:]).encode('utf-8')
    if canonical(json.loads(candidate)) != canonical(old):
        raise ValueError('Reconstructed task prefix is not equivalent')
    return candidate


def reconstruct_proposal_baseline(order, proposal, raw_order=None):
    """Accept only exact byte-hash matches, without asserting historical authority."""
    proposed = proposal.get('tasks')
    if not isinstance(proposed, list) or not proposed or not isinstance(proposed[0], dict):
        raise ValueError('Proposal task list missing')
    index = [i for i, task in enumerate(order['tasks']) if task.get('id') == proposed[0].get('id')]
    if len(index) != 1: raise ValueError('First proposal task ambiguous')
    old = {**order, 'tasks':order['tasks'][:index[0]]}
    target = proposal.get('orderSha256')
    candidates = []
    if raw_order is not None:
        try: candidates.append(compact_task_prefix(raw_order, old))
        except (UnicodeError, ValueError, json.JSONDecodeError): pass
    for ascii_mode in (True, False):
        for sort_mode in (True, False):
            for indent in (None, 2):
                data = json.dumps(old, ensure_ascii=ascii_mode, sort_keys=sort_mode, indent=indent).encode()
                candidates.extend((data, data+b'\n'))
    matches = [data for data in candidates if hashlib.sha256(data).hexdigest() == target]
    if not isinstance(target, str) or not matches:
        raise ValueError('Proposal baseline bytes cannot be reconstructed')
    return old, matches[0]


def write_new(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(data); stream.flush(); os.fsync(stream.fileno())


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2)+'\n').encode()


class MissingPrefixReceipt(ValueError):
    pass


def permitted_pflanzenzelle_artifact(task_id, attempt_name, path):
    """Narrow exception for the already referenced immutable retake folder."""
    if (task_id != 'lesson-0d9c73d387299974834e8529750ec752f7d900a196297094c6d9e6718cd5e5d0' or
            attempt_name != 'attempt-686597eb07f04ce19820271523d0df1f'):
        return False
    info = path.lstat()
    if path.name == 'pflanzenzelle-retake-selection-001.json':
        return stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600
    if path.name != 'retake-pflanzenzelle-001' or not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o700:
        return False
    # Reject links, special files and non-private descendants, without reading
    # or trusting their contents or following any link.
    for root, dirs, files in os.walk(path, followlinks=False):
        for name in dirs + files:
            child = Path(root)/name
            mode = child.lstat().st_mode
            if not ((stat.S_ISDIR(mode) and stat.S_IMODE(mode) == 0o700) or
                    (stat.S_ISREG(mode) and stat.S_IMODE(mode) == 0o600)):
                return False
    return True


def capture_prefix(work, task_id):
    """Reconstruct a semantic prefix now, never claim it was a historical order."""
    work = Path(work)
    order_path = private_file(work/'order.json')
    current = watch.read(order_path)
    binding.fleet.validate_order(current)
    tasks = current.get('tasks')
    if not isinstance(tasks, list): raise ValueError('Invalid order task list')
    matches = [i for i, task in enumerate(tasks) if task.get('id') == task_id]
    if len(matches) != 1: raise ValueError('Target missing or duplicated')
    prefix = {**current, 'tasks':tasks[:matches[0] + 1]}
    binding.fleet.validate_order(prefix)
    order_bytes = encoded(prefix)
    order_sha = hashlib.sha256(order_bytes).hexdigest()
    task_root = work/'tasks'
    if task_root.is_symlink() or not task_root.is_dir(): raise ValueError('Unsafe task ledger')
    receipts = {}
    for task in prefix['tasks']:
        directory = task_root/task['id']
        if directory.is_symlink(): raise ValueError('Unsafe task directory')
        receipt = directory/'receipt.local.json'
        if not receipt.exists() and not receipt.is_symlink(): raise MissingPrefixReceipt('Earlier receipt missing')
        receipts[task['id']] = digest(private_file(receipt))
    after = watch.read(private_file(order_path))
    binding.fleet.validate_order(after)
    if (canonical({k:v for k,v in after.items() if k != 'tasks'}) != canonical({k:v for k,v in prefix.items() if k != 'tasks'}) or
            len(after['tasks']) < len(prefix['tasks']) or
            canonical(after['tasks'][:len(prefix['tasks'])]) != canonical(prefix['tasks'])):
        raise ValueError('Order prefix changed during capture')
    for ident, expected in receipts.items():
        directory = task_root/ident
        if directory.is_symlink() or digest(private_file(directory/'receipt.local.json')) != expected:
            raise ValueError('Receipt changed during capture')
    return order_bytes, {'schema':'fleet-receipt-snapshot-v1','orderSha256':order_sha,'receipts':receipts}


def bootstrap(work, task_id, prep, selection, directory, proposal_baseline=None, baseline_kind=None):
    """Create a new immutable evidence bundle or fail closed on partial output."""
    directory = Path(directory)
    if directory.exists() or directory.is_symlink(): raise ValueError('Evidence already exists')
    order_bytes, receipts = capture_prefix(work, task_id)
    order_sha = hashlib.sha256(order_bytes).hexdigest()
    taskdir = work/'tasks'/task_id
    os.mkdir(directory, 0o700)
    if proposal_baseline is None: raise ValueError('Proposal baseline evidence required')
    write_new(directory/'proposal-order.json', proposal_baseline)
    order_file, receipts_file = directory/'order.json', directory/'receipts.json'
    write_new(order_file, order_bytes); write_new(receipts_file, encoded(receipts))
    pins = {'orderSha256':order_sha, 'orderSnapshotPath':str(order_file),
            'receiptSnapshotPath':str(receipts_file), 'receiptSnapshotSha256':digest(receipts_file),
            'receiptSha256':digest(private_file(taskdir/'receipt.local.json')),
            'materializedSha256':digest(private_file(taskdir/'materialized.json')),
            'preparationSha256':digest(prep), 'selectionSha256':digest(selection)}
    binding.build(work, task_id, prep, selection, pins)
    pins_file = directory/'pins.json'; write_new(pins_file, encoded(pins))
    config = {'fleetWork':str(work), 'taskId':task_id, 'preparation':str(prep), 'selection':str(selection), 'pins':str(pins_file)}
    write_new(directory/'config.json', encoded(config))
    write_new(directory/'evidence.json', encoded({'schema':'lesson-review-bootstrap-v1', 'reconstructedNow':True,
              'orderSnapshotScope':'semantic-prefix-through-target',
              'proposalBaselineKind':baseline_kind, 'proposalBaselineSha256':digest(directory/'proposal-order.json'),
              'historicalAuthorizationProven':False, 'configSha256':digest(directory/'config.json'),
              'pinsSha256':digest(pins_file), 'releaseApproved':False}))
    return config


def step(manifest, workspace, runner=None):
    work = Path(manifest['fleetWork'])
    if (not work.is_absolute() or work.is_symlink() or not work.is_dir() or work.stat().st_mode & 0o077 or
            not work.resolve().is_relative_to(PRIVATE)):
        raise ValueError('Unsafe fleet workspace')
    entries = manifest.get('sources')
    if not isinstance(entries, list) or not entries: raise ValueError('Sources required')
    order = watch.read(private_file(work/'order.json'))
    found = [item for entry in entries for item in identify(entry, work, order)]
    if len({x[0] for x in found}) != len(found): raise ValueError('Duplicate task across sources')
    # A previous systemd child can outlive its launcher. The watcher does not
    # persist a verifiable unit identity, so its running state blocks all work.
    for task_workspace in workspace.iterdir():
        task_id = task_workspace.name
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,100}', task_id):
            return {'phase':'error','errorClass':'UnsafeWorkspace','releaseApproved':False}
        if task_workspace.is_symlink() or not task_workspace.is_dir() or task_workspace.stat().st_mode & 0o077:
            return {'taskId':task_id,'phase':'error','errorClass':'UnsafeWorkspace','releaseApproved':False}
        for attempt in task_workspace.iterdir():
            if attempt.is_symlink() or not attempt.is_dir() or attempt.stat().st_mode & 0o077 or not re.fullmatch(r'attempt-[0-9a-f]{32}', attempt.name):
                return {'taskId':task_id,'phase':'error','errorClass':'UnsafeAttempt','releaseApproved':False}
            allowed = {'proposal-order.json','order.json','receipts.json','pins.json','config.json','evidence.json','watcher'}
            if any(child.is_symlink() or (child.name not in allowed and
                   not permitted_pflanzenzelle_artifact(task_id, attempt.name, child)) for child in attempt.iterdir()):
                return {'taskId':task_id,'phase':'error','errorClass':'UnsafeAttempt','releaseApproved':False}
            watcher_dir = attempt/'watcher'
            if watcher_dir.exists():
                if not watcher_dir.is_dir() or watcher_dir.stat().st_mode & 0o077 or any(child.name != task_id or child.is_symlink() or not child.is_dir() or child.stat().st_mode & 0o077 for child in watcher_dir.iterdir()):
                    return {'taskId':task_id,'phase':'error','errorClass':'UnsafeAttempt','releaseApproved':False}
                child_dir = watcher_dir/task_id
                if child_dir.exists() and any(child.name not in {'state.json','binding.json'} or child.is_symlink() or not child.is_file() for child in child_dir.iterdir()):
                    return {'taskId':task_id,'phase':'error','errorClass':'UnsafeAttempt','releaseApproved':False}
            state = attempt/'watcher'/task_id/'state.json'
            if state.exists() and str(watch.read(private_file(state)).get('phase','')).startswith('running-'):
                return {'taskId':task_id,'phase':'interrupted-held','reason':'ChildTerminationUnverified','releaseApproved':False}
    holds = []
    for task_id, prep, selection, proposal_baseline, baseline_kind in found:
        taskdir = work/'tasks'/task_id
        if not (taskdir/'materialized.json').is_file(): continue
        task_workspace = workspace/task_id
        if task_workspace.is_symlink(): return {'taskId':task_id, 'phase':'error', 'errorClass':'UnsafeWorkspace', 'releaseApproved':False}
        task_workspace.mkdir(mode=0o700, exist_ok=True)
        if task_workspace.stat().st_mode & 0o077: return {'taskId':task_id, 'phase':'error', 'errorClass':'UnsafeWorkspace', 'releaseApproved':False}
        attempts = sorted(task_workspace.iterdir())
        if any(p.is_symlink() or not p.is_dir() or not re.fullmatch(r'attempt-[0-9a-f]{32}', p.name) for p in attempts):
            return {'taskId':task_id, 'phase':'error', 'errorClass':'UnsafeAttempt', 'releaseApproved':False}
        completed = [p for p in attempts if (p/'evidence.json').is_file() and not (p/'evidence.json').is_symlink()]
        if len(completed) > 1: return {'taskId':task_id, 'phase':'error', 'errorClass':'AmbiguousEvidence', 'releaseApproved':False}
        if completed:
            bundle = completed[0]
        elif len(attempts) >= 3:
            holds.append({'taskId':task_id, 'reason':'AttemptLimit'}); continue
        else:
            bundle = task_workspace/('attempt-'+uuid.uuid4().hex)
            try:
                # Missing receipts are normal waiting, not a failed attempt.
                # bootstrap captures again; a receipt race is handled likewise.
                capture_prefix(work, task_id)
                bootstrap(work, task_id, prep, selection, bundle, proposal_baseline, baseline_kind)
            except MissingPrefixReceipt:
                # If a race occurred after a partial bundle was created, keep
                # it as evidence; normal missing-receipt waits create nothing.
                holds.append({'taskId':task_id, 'reason':'MissingPrefixReceipt'}); continue
            except (ValueError, OSError, KeyError, TypeError):
                return {'taskId':task_id, 'phase':'error', 'errorClass':'BootstrapFailure', 'releaseApproved':False}
        try:
            config_path = private_file(bundle/'config.json'); evidence = watch.read(private_file(bundle/'evidence.json'))
            if (evidence.get('configSha256') != digest(config_path) or evidence.get('pinsSha256') != digest(private_file(bundle/'pins.json')) or
                    evidence.get('proposalBaselineSha256') != digest(private_file(bundle/'proposal-order.json')) or
                    digest(bundle/'proposal-order.json') != hashlib.sha256(proposal_baseline).hexdigest() or
                    evidence.get('proposalBaselineKind') != baseline_kind):
                raise ValueError('Bootstrap evidence changed')
            config = watch.read(config_path)
            if config != {'fleetWork':str(work), 'taskId':task_id, 'preparation':str(prep), 'selection':str(selection), 'pins':str(bundle/'pins.json')}:
                raise ValueError('Stored config differs')
        except (ValueError, OSError, KeyError, TypeError):
            return {'taskId':task_id,'phase':'error','errorClass':'EvidenceIntegrity','releaseApproved':False}
        watcher_workspace = bundle/'watcher'
        watcher_workspace.mkdir(mode=0o700, exist_ok=True)
        if watcher_workspace.is_symlink() or watcher_workspace.stat().st_mode & 0o077:
            return {'taskId':task_id,'phase':'error','errorClass':'UnsafeWorkspace','releaseApproved':False}
        state_path = watcher_workspace/task_id/'state.json'
        if state_path.exists():
            phase = watch.read(private_file(state_path)).get('phase')
            if phase in ('held','error','running-segment','running-whole','running-verify'):
                # The watcher has no persisted child identity. Even with the
                # orchestration lock held, a previous systemd child may live.
                holds.append({'taskId':task_id,'reason':'InterruptedChildUnverified' if str(phase).startswith('running-') else phase}); continue
        kwargs = {} if runner is None else {'runner':runner}
        try: result = watch.tick(config, watcher_workspace, digest(config_path), **kwargs)
        except (ValueError, OSError, KeyError, TypeError):
            return {'taskId':task_id, 'phase':'error', 'errorClass':'WatcherFailure', 'releaseApproved':False}
        output = {'taskId':task_id, 'phase':result['phase'], 'releaseApproved':False, 'reconstructedNow':True, 'holds':holds}
        if result['phase'] == 'error': output['errorClass'] = 'WatcherFailure'
        return output
    return {'phase':'idle-or-held', 'holds':holds, 'releaseApproved':False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True); parser.add_argument('--workspace', type=Path, required=True)
    args = parser.parse_args(); manifest = watch.read(private_file(args.manifest))
    workspace = args.workspace
    if (not workspace.is_absolute() or workspace.is_symlink() or not workspace.is_dir() or
            not workspace.resolve().is_relative_to(PRIVATE) or workspace.stat().st_mode & 0o077 or
            workspace.resolve().is_relative_to(Path(manifest['fleetWork']).resolve())):
        parser.error('Existing private workspace outside fleet work required')
    os.umask(0o077)
    fd = os.open(PRIVATE/'.lesson-review-watcher.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, 'a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            try: result = step(manifest, workspace)
            except (ValueError, OSError, KeyError, TypeError): result = {'phase':'error', 'errorClass':'InputFailure', 'releaseApproved':False}
    except BlockingIOError:
        result = {'phase':'error', 'errorClass':'LockBusy', 'releaseApproved':False}
    print(json.dumps(result))
    if result['phase'] == 'error': sys.exit(1)


if __name__ == '__main__': main()
