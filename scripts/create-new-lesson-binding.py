"""Create a private hash binding for a materialized lesson; never submit or approve.

Pins JSON must independently provide orderSha256, receiptSha256,
materializedSha256, preparationSha256 and selectionSha256. These pins detect
changes but are not signatures or proof of authorization. This tool is offline.
Optional append-only mode additionally requires orderSnapshotPath (whose bytes
hash to orderSha256), receiptSnapshotPath and receiptSnapshotSha256. The receipt
snapshot binds the presence and content of every task receipt in that order.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bridge = load('binding_bridge', 'propose-new-lesson-fleet-order.py')
review = load('binding_review', 'review-new-lesson-fleet.py')
prepare, fleet = bridge.prepare, bridge.fleet
PRIVATE = bridge.PRIVATE


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def validate_episode_uniqueness(work, tasks):
    """Only a byte-identical, explicitly failed retake may have one recovery.

    A recovery is another delivery attempt, not a second lesson or a changed
    source. Keep every old row/receipt intact and verify its actual failure.
    """
    groups = {}
    for task in tasks:
        groups.setdefault(task['episodeSha256'], []).append(task)
    for sha, rows in groups.items():
        if len(rows) == 1: continue
        if len(rows) != 2: raise ValueError('Duplicate episode without unique failed recovery')
        original, retry = rows
        expected = 'lesson-retake-recovery-' + hashlib.sha256((original['id'] + '\0' + sha + '\0new').encode()).hexdigest()[:40]
        if (original.get('kind') != 'retake' or original.get('reviewKind') != 'lesson-turn-retake' or
                original.get('recoveryForTaskId') or retry.get('id') != expected or
                retry.get('recoveryForTaskId') != original['id'] or retry.get('kind') != 'retake' or
                retry.get('reviewKind') != 'lesson-turn-retake' or retry.get('preferredServer') != 'new'):
            raise ValueError('Duplicate episode is not a declared failed-retake recovery')
        status = Path(work) / 'tasks' / original['id'] / 'status.json'
        if status.is_symlink() or not status.is_file(): raise ValueError('Missing original failure')
        failure = prepare.read(status)
        if (failure.get('state') != 'failed' or
                failure.get('last_error') != 'RuntimeError: Storage budget/free-space limit reached; completed candidates retained'):
            raise ValueError('Recovery original is not a confirmed storage failure')
        old, new = Path(original['batchFolder']), Path(retry['batchFolder'])
        for name in ('episode.json', 'mapping.json', 'provenance.json'):
            a, b = old / name, new / name
            if (a.is_symlink() or b.is_symlink() or not a.is_file() or not b.is_file() or
                    a.read_bytes() != b.read_bytes()):
                raise ValueError('Recovery differs from original retake bytes')
        if bridge.sha(old / 'episode.json') != sha:
            raise ValueError('Recovery episode SHA differs from source bytes')
        for folder in (old, Path(work) / 'tasks' / original['id']):
            if any((folder / name).exists() for name in ('materialized.json', 'original.mp3', 'report.json')):
                raise ValueError('Failed recovery source already has completed audio')


def capture_order_snapshot(work, expected_order_sha):
    """Read a baseline only while the independently pinned order is current.

    Caller must write returned values to new private files and pin both files.
    A previously appended order cannot be reconstructed by this function.
    """
    work = Path(work); path = work / 'order.json'
    if (not re.fullmatch(r'[0-9a-f]{64}', str(expected_order_sha)) or path.is_symlink() or
            not path.is_file() or bridge.sha(path) != expected_order_sha):
        raise ValueError('Order does not match independently pinned baseline')
    order_bytes = path.read_bytes()
    if hashlib.sha256(order_bytes).hexdigest() != expected_order_sha:
        raise ValueError('Order changed during snapshot')
    order = json.loads(order_bytes)
    fleet.validate_order(order)
    if not isinstance(order.get('tasks'), list): raise ValueError('Order task list required')
    if (work / 'tasks').is_symlink(): raise ValueError('Unsafe task ledger')
    receipts = {}
    for task in order['tasks']:
        directory = work / 'tasks' / task['id']
        if directory.is_symlink(): raise ValueError('Unsafe task directory')
        receipt = directory / 'receipt.local.json'
        if receipt.is_symlink(): raise ValueError('Unsafe receipt')
        if receipt.exists() and not receipt.is_file(): raise ValueError('Invalid receipt')
        receipts[task['id']] = bridge.sha(receipt) if receipt.exists() else None
    if bridge.sha(path) != expected_order_sha:
        raise ValueError('Order changed during snapshot')
    for ident, expected in receipts.items():
        receipt = work / 'tasks' / ident / 'receipt.local.json'
        if receipt.is_symlink() or (bridge.sha(receipt) if receipt.is_file() else None) != expected:
            raise ValueError('Receipt changed during snapshot')
    return order_bytes, {'schema': 'fleet-receipt-snapshot-v1', 'orderSha256': expected_order_sha, 'receipts': receipts}


def validate_order_snapshot(work, pins):
    """Return current order only if it extends the pinned snapshot unchanged."""
    current_path = Path(work) / 'order.json'
    if not re.fullmatch(r'[0-9a-f]{64}', str(pins.get('orderSha256', ''))):
        raise ValueError('Invalid pinned order SHA')
    if current_path.is_symlink() or not current_path.is_file():
        raise ValueError('Unsafe current order')
    fields = ('orderSnapshotPath', 'receiptSnapshotPath', 'receiptSnapshotSha256')
    present = [k in pins for k in fields]
    if not any(present):
        if bridge.sha(current_path) != pins.get('orderSha256'):
            raise ValueError('Order changed without append-only snapshot')
        order = prepare.read(current_path)
        fleet.validate_order(order)
        return order
    if not all(present):
        raise ValueError('Incomplete append-only snapshot pins')
    for key in ('orderSnapshotPath', 'receiptSnapshotPath'):
        value = pins[key]
        if not isinstance(value, str) or not Path(value).is_absolute():
            raise ValueError('Snapshot path must be absolute')
        p = Path(value)
        if p.is_symlink() or not p.is_file() or p.stat().st_mode & 0o077 or p.parent.stat().st_mode & 0o077:
            raise ValueError('Snapshot must be a private regular file')
    snapshot_path, receipts_path = Path(pins['orderSnapshotPath']), Path(pins['receiptSnapshotPath'])
    if (bridge.sha(snapshot_path) != pins.get('orderSha256') or
            not re.fullmatch(r'[0-9a-f]{64}', str(pins.get('receiptSnapshotSha256', ''))) or
            bridge.sha(receipts_path) != pins['receiptSnapshotSha256']):
        raise ValueError('Snapshot SHA mismatch')
    old, current, receipts = (prepare.read(p) for p in (snapshot_path, current_path, receipts_path))
    fleet.validate_order(old); fleet.validate_order(current)
    if not isinstance(old.get('tasks'), list) or not isinstance(current.get('tasks'), list):
        raise ValueError('Order task lists required')
    old_tasks, tasks = old['tasks'], current['tasks']
    if (len(tasks) < len(old_tasks) or canonical(tasks[:len(old_tasks)]) != canonical(old_tasks) or
            canonical({k:v for k,v in old.items() if k != 'tasks'}) != canonical({k:v for k,v in current.items() if k != 'tasks'})):
        raise ValueError('Order is not an exact append-only extension')
    folders = [str(Path(t['batchFolder']).resolve()) for t in tasks]
    if len(set(folders)) != len(folders):
        raise ValueError('Duplicate folder in order extension')
    validate_episode_uniqueness(work, tasks)
    expected_ids = {t['id'] for t in old_tasks}
    if (not isinstance(receipts, dict) or receipts.get('schema') not in ('fleet-receipt-snapshot-v1', 'fleet-receipt-snapshot-v2') or
            receipts.get('orderSha256') != pins['orderSha256'] or not isinstance(receipts.get('receipts'), dict) or
            set(receipts['receipts']) != expected_ids):
        raise ValueError('Incomplete receipt snapshot')
    for ident, expected in receipts['receipts'].items():
        directory = Path(work) / 'tasks' / ident
        if (Path(work) / 'tasks').is_symlink() or directory.is_symlink(): raise ValueError('Unsafe task ledger')
        path = directory / 'receipt.local.json'
        if expected is None:
            if receipts['schema'] == 'fleet-receipt-snapshot-v1':
                if path.exists() or path.is_symlink(): raise ValueError('Formerly absent receipt changed')
            elif path.exists() or path.is_symlink():
                # V2 records absence at capture without freezing a normal
                # future submission forever. Existing hashed receipts remain
                # immutable. Validate any new receipt against its same exact
                # order task and logical server, never a new task/endpoint.
                if path.is_symlink() or not path.is_file(): raise ValueError('Unsafe newly present receipt')
                value = prepare.read(path)
                task = next(t for t in old_tasks if t['id'] == ident)
                server = next((s for s in old['servers'] if s['id'] == value.get('server')), None)
                if (not server or value.get('base') != server['base'] or value.get('digest') != task['episodeSha256'] or
                        not re.fullmatch(r'[A-Za-z0-9_-]+', str(value.get('job_id', ''))) or not value.get('job_token')):
                    raise ValueError('New receipt differs from snapshotted task or server')
        elif (not isinstance(expected, str) or not re.fullmatch(r'[0-9a-f]{64}', expected) or
              path.is_symlink() or not path.is_file() or bridge.sha(path) != expected):
            raise ValueError('Pinned old receipt changed')
    return current


def build(work, task_id, preparation_path, selection_path, pins, repos=prepare.REPOS):
    work, preparation_path, selection_path = map(Path, (work, preparation_path, selection_path))
    if not isinstance(task_id, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,100}', task_id):
        raise ValueError('Invalid task ID')
    taskdir = work / 'tasks' / task_id
    paths = {'orderSha256': work / 'order.json', 'receiptSha256': taskdir / 'receipt.local.json',
             'materializedSha256': taskdir / 'materialized.json', 'preparationSha256': preparation_path,
             'selectionSha256': selection_path}
    for key, path in paths.items():
        if key == 'orderSha256': continue
        if path.is_symlink() or not path.is_file() or not re.fullmatch(r'[0-9a-f]{64}', str(pins.get(key, ''))) or bridge.sha(path) != pins[key]:
            raise ValueError('Missing, unsafe or changed pinned input: ' + key)
    current_order_sha = bridge.sha(paths['orderSha256'])
    order = validate_order_snapshot(work, pins)
    if 'orderSnapshotPath' in pins and task_id not in {t['id'] for t in prepare.read(pins['orderSnapshotPath'])['tasks']}:
        raise ValueError('Reviewed task is not in the pinned order')
    tasks = order.get('tasks')
    if not isinstance(tasks, list):
        raise ValueError('Invalid order tasks')
    candidates = [t for t in tasks if t['id'] == task_id]
    if len(candidates) != 1 or candidates[0]['kind'] != 'lesson':
        raise ValueError('Task missing, duplicated or not a lesson')
    task = candidates[0]
    folder = Path(task['batchFolder'])
    if (not folder.is_absolute() or folder.is_symlink() or not folder.is_dir() or folder.stat().st_mode & 0o077 or
            folder.resolve().parent != preparation_path.resolve().parent):
        raise ValueError('Invalid prepared batch folder')
    if sum(Path(t['batchFolder']).resolve() == folder.resolve() for t in tasks) != 1 or sum(t['episodeSha256'] == task['episodeSha256'] for t in tasks) != 1:
        raise ValueError('Duplicate batch folder or episode in order')
    prep, selection = prepare.read(preparation_path), prepare.read(selection_path)
    rows = prep.get('batches')
    if (not isinstance(rows, list) or not isinstance(selection, dict) or
            any(not isinstance(x, dict) or not isinstance(x.get('id'), str) or not isinstance(x.get('batchFolder'), str) for x in rows) or
            len({x['id'] for x in rows}) != len(rows) or len({str(Path(x['batchFolder']).resolve()) for x in rows}) != len(rows)):
        raise ValueError('Invalid preparation or selection')
    matches = [x for x in rows if isinstance(x, dict) and x.get('batchFolder') == str(folder)]
    if len(matches) != 1:
        raise ValueError('Prepared folder is missing or duplicated')
    row = matches[0]
    if task_id != 'lesson-' + hashlib.sha256(row['id'].encode()).hexdigest():
        raise ValueError('Lesson ID differs from task ID')
    choices = selection.get('paths')
    if (not isinstance(choices, list) or selection.get('requested') != len(choices) or
            any(not isinstance(x, dict) or not isinstance(x.get('id'), str) for x in choices) or
            len({x['id'] for x in choices}) != len(choices)):
        raise ValueError('Invalid original selection')
    selected = [x for x in choices if x['id'] == row['id']]
    if len(selected) != 1:
        raise ValueError('Prepared ID missing or duplicated in selection')
    scoped_selection = {**selection, 'requested': 1, 'paths': selected}
    rebuilt = prepare.prepare(scoped_selection, repos, lambda: {'gateOpen': True, 'publicCataloguesVerified': True})
    if 'registryEntrySha256' not in row and prep.get('registrySha256') != rebuilt['registrySha256']:
        raise ValueError('Registry changed')
    rebuilt_rows = [x for x in rebuilt['batches'] if x['id'] == row['id']]
    if len(rebuilt_rows) != 1:
        raise ValueError('Prepared ID missing from selection')
    expected = rebuilt_rows[0]
    if 'registryEntrySha256' in row and row['registryEntrySha256'] != expected['registryEntrySha256']:
        raise ValueError('Selected registry entry changed')
    for key in ('id', 'reviewerId', 'reviewArtifact', 'reviewArtifactSha256'):
        if row.get(key) != expected[key]:
            raise ValueError('Preparation or editorial review differs from selection')
    for name in ('episode', 'mapping'):
        path = folder / (name + '.json')
        if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077 or prepare.read(path) != expected[name]:
            raise ValueError('Prepared episode or mapping differs from reviewed source')
    episode_hash = bridge.sha(folder / 'episode.json')
    if row.get('episodeSha256') != episode_hash or task['episodeSha256'] != episode_hash:
        raise ValueError('Episode SHA mismatch')
    receipt = prepare.read(paths['receiptSha256'])
    server = next((s for s in order['servers'] if s['id'] == receipt.get('server')), None)
    job = receipt.get('job_id')
    if (not server or receipt.get('base') != server['base'] or receipt.get('digest') != episode_hash or
            not isinstance(job, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', job) or
            not isinstance(receipt.get('job_token'), str) or not receipt['job_token']):
        raise ValueError('Foreign or invalid task receipt')
    task_root = work / 'tasks'
    if taskdir.is_symlink() or not taskdir.is_dir() or task_root.is_symlink():
        raise ValueError('Unsafe task ledger')
    for other in task_root.iterdir():
        if other.is_symlink() or not other.is_dir():
            raise ValueError('Unexpected task ledger entry')
        if other == taskdir:
            continue
        for name in ('receipt.local.json', 'submission.local.json'):
            p = other / name
            if p.exists():
                if p.is_symlink() or not p.is_file():
                    raise ValueError('Unsafe ledger entry')
                candidate = prepare.read(p)
                if candidate.get('digest') == episode_hash or (candidate.get('base') == receipt['base'] and candidate.get('job_id') == job):
                    raise ValueError('Duplicate episode or job in ledger')
    manifest = prepare.read(paths['materializedSha256'])
    intent_path = taskdir / 'materialization.local.json'
    if intent_path.is_symlink() or not intent_path.is_file():
        raise ValueError('Missing materialization intent')
    intent = prepare.read(intent_path)
    if intent != {**manifest, 'base': receipt['base'], 'job_id': job}:
        raise ValueError('Materialization intent differs from receipt or manifest')
    for name, key in (('original.mp3', 'audioSha256'), ('report.json', 'reportSha256')):
        if (not re.fullmatch(r'[0-9a-f]{64}', str(manifest.get(key, ''))) or
                (taskdir / name).is_symlink() or not (taskdir / name).is_file() or bridge.sha(taskdir / name) != manifest[key]
                or (folder / name).is_symlink() or not (folder / name).is_file() or bridge.sha(folder / name) != manifest[key]):
            raise ValueError('Materialized audio or report differs')
    foreign = folder / 'receipt.local.json'
    if foreign.exists():
        r = prepare.read(foreign)
        if any(r.get(key) != receipt.get(key) for key in ('base', 'job_id', 'job_token')):
            raise ValueError('Foreign batch receipt')
    binding = {'schema': 'new-lesson-binding-v1', 'episodeSha256': episode_hash,
               'mappingSha256': bridge.sha(folder / 'mapping.json'), 'materializedSha256': pins['materializedSha256'],
               'materializedPath': str(paths['materializedSha256'].resolve()), 'preparationSha256': pins['preparationSha256'],
               'orderSha256': pins['orderSha256'], 'receiptSha256': pins['receiptSha256'], 'selectionSha256': pins['selectionSha256'],
               'reviewArtifactSha256': row['reviewArtifactSha256'], 'sourceSha256': expected['mapping'][0]['sourceSha256'],
               'scriptSha256': expected['mapping'][0]['scriptSha256'], 'taskId': task_id, 'lessonId': row['id'],
               'releaseApproved': False}
    if 'orderSnapshotPath' in pins:
        binding['receiptSnapshotSha256'] = pins['receiptSnapshotSha256']
    if 'registryEntrySha256' in row:
        binding['registryEntrySha256'] = row['registryEntrySha256']
    review.validate(folder, binding, repos)
    if (bridge.sha(paths['orderSha256']) != current_order_sha or
            any(bridge.sha(path) != pins[key] for key, path in paths.items() if key != 'orderSha256')):
        raise ValueError('Pinned input changed during validation')
    validate_order_snapshot(work, pins)
    return binding


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fleet-work', type=Path, required=True)
    parser.add_argument('--task-id')
    parser.add_argument('--preparation', type=Path)
    parser.add_argument('--selection', type=Path)
    parser.add_argument('--pins', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--snapshot-dir', type=Path, help='Create a new private order and receipt baseline before appending')
    parser.add_argument('--expected-order-sha256', help='Independently pinned current order SHA for snapshot creation')
    args = parser.parse_args()
    if args.snapshot_dir is not None:
        if any(x is not None for x in (args.task_id, args.preparation, args.selection, args.pins, args.output)):
            parser.error('Snapshot mode cannot create a binding')
        work, target = args.fleet_work, args.snapshot_dir.absolute()
        if (work.is_symlink() or not work.is_dir() or not work.resolve().is_relative_to(PRIVATE) or work.stat().st_mode & 0o077 or
                target.exists() or target.is_symlink() or not target.resolve().is_relative_to(PRIVATE) or
                target.resolve().is_relative_to(work.resolve()) or not target.parent.is_dir() or target.parent.stat().st_mode & 0o077):
            parser.error('Snapshot inputs and new output must be private')
        order_bytes, receipts = capture_order_snapshot(work, args.expected_order_sha256)
        os.umask(0o077); os.mkdir(target, 0o700)
        for name, data in (('order.json', order_bytes), ('receipts.json', json.dumps(receipts, ensure_ascii=False, indent=2).encode())):
            fd = os.open(target / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(data); stream.flush(); os.fsync(stream.fileno())
        print(json.dumps({'orderSnapshotPath': str(target/'order.json'), 'orderSha256': bridge.sha(target/'order.json'),
                          'receiptSnapshotPath': str(target/'receipts.json'), 'receiptSnapshotSha256': bridge.sha(target/'receipts.json')}))
        return
    if args.expected_order_sha256 is not None or any(x is None for x in (args.task_id, args.preparation, args.selection, args.pins, args.output)):
        parser.error('Binding mode requires task ID, preparation, selection, pins and output')
    for path in (args.fleet_work, args.preparation, args.selection, args.pins):
        if not path.exists() or not path.resolve().is_relative_to(PRIVATE) or path.is_symlink():
            parser.error('All inputs must exist in private production storage')
    for path in (args.preparation, args.selection, args.pins):
        if not path.is_file() or path.stat().st_mode & 0o077 or path.parent.stat().st_mode & 0o077:
            parser.error('Input files and their directories must be private')
    output = args.output.absolute()
    if (not output.resolve().is_relative_to(PRIVATE) or output.exists() or output.is_symlink() or
            not output.parent.is_dir() or output.parent.stat().st_mode & 0o077 or
            output.resolve().is_relative_to(args.fleet_work.resolve())):
        parser.error('Output must be a new private file outside fleet work')
    os.umask(0o077)
    pins = prepare.read(args.pins)
    binding = build(args.fleet_work, args.task_id, args.preparation, args.selection, pins)
    if build(args.fleet_work, args.task_id, args.preparation, args.selection, pins) != binding:
        raise ValueError('Inputs changed during binding')
    fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(binding, stream, ensure_ascii=False, indent=2)
    print(json.dumps({'binding': str(output), 'releaseApproved': False}))


if __name__ == '__main__': main()
