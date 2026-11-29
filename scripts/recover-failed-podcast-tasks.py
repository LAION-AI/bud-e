"""Dry-run by default: append only four confirmed storage-failed retries.

No API calls, quota changes, old receipt/status edits or implicit resubmission.
Fleet alone submits a new explicitly marked task to its preferred new server.
"""
import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('storage_recovery_queue', HERE / 'queue-source-exact-lesson-retakes.py')
queue = importlib.util.module_from_spec(spec); spec.loader.exec_module(queue)
fleet = queue.qa.binding.fleet
PRIVATE = queue.qa.PRIVATE
ALLOWED = (
    'lesson-retake-auto-3bd177c02b79c21874887de3f846dc02b72f232a',
    'lesson-retake-auto-eae4c7dd1d7320c0972cddba4114f1465f122877',
    'lesson-retake-auto-acb8e64213700de56faddb491491e44ef74ad184',
    'lesson-retake-auto-2065e2dc96c846d6875bbf5f8f6c6fb69f90bb6d',
)
STORAGE_ERROR = 'RuntimeError: Storage budget/free-space limit reached; completed candidates retained'
FILES = ('episode.json', 'mapping.json', 'provenance.json')
OUTPUTS = ('materialized.json', 'materialization.local.json', 'original.mp3', 'report.json')


def checked(path, directory=False):
    path = Path(path)
    if (not path.is_absolute() or path.is_symlink() or not path.resolve().is_relative_to(PRIVATE.resolve()) or
            path.stat().st_mode & 0o077 or (not path.is_dir() if directory else not path.is_file())):
        raise ValueError('Private, nonsymlink production path required')
    return path


def digest(path): return hashlib.sha256(checked(path).read_bytes()).hexdigest()
def read(path): return json.loads(checked(path).read_bytes())


def plan(work, output_parent, order, task_id):
    if task_id not in ALLOWED:
        raise ValueError('Task is not one of the four authorized storage failures')
    old = [t for t in order['tasks'] if t['id'] == task_id]
    if len(old) != 1 or old[0].get('kind') != 'retake' or old[0].get('reviewKind') != 'lesson-turn-retake':
        raise ValueError('Original must be one marked lesson retake')
    old = old[0]; batch = checked(old['batchFolder'], True); td = checked(work / 'tasks' / task_id, True)
    status_path = td / 'status.json'; status = read(status_path)
    if status.get('state') != 'failed' or status.get('last_error') != STORAGE_ERROR:
        raise ValueError('Not an explicitly confirmed storage-budget failure')
    if any((folder / name).exists() or (folder / name).is_symlink() for folder in (td, batch) for name in OUTPUTS):
        raise ValueError('Original already has materialization/audio/report evidence; refusing duplicate')
    receipt_path = td / 'receipt.local.json'; receipt = read(receipt_path)
    old_server = next(s for s in order['servers'] if s['id'] == 'old')
    if receipt.get('server') != 'old' or receipt.get('base') != old_server['base'] or receipt.get('digest') != old['episodeSha256']:
        raise ValueError('Original receipt does not bind this old-server episode')
    copies = {name: checked(batch / name).read_bytes() for name in FILES}
    sha = hashlib.sha256(copies['episode.json']).hexdigest(); provenance = json.loads(copies['provenance.json'])
    if (sha != old['episodeSha256'] or provenance.get('episodeSha256') != sha or
            provenance.get('mappingSha256') != hashlib.sha256(copies['mapping.json']).hexdigest() or
            provenance.get('reviewKind') != 'lesson-turn-retake'):
        raise ValueError('Original retake episode/mapping/provenance hashes disagree')
    selections = [p for p in batch.parent.glob('*.json') if not p.is_symlink() and
                  digest(p) == provenance.get('selectionSha256')]
    if not selections:
        raise ValueError('Missing exact original hash-bound retake selection')
    selection = sorted(selections)[0]; selection_bytes = selection.read_bytes()
    recovery_id = 'lesson-retake-recovery-' + hashlib.sha256((task_id + '\0' + sha + '\0new').encode()).hexdigest()[:40]
    parent = output_parent / recovery_id; target = parent / 'batch'
    task = {'id': recovery_id, 'kind': 'retake', 'reviewKind': 'lesson-turn-retake', 'batchFolder': str(target),
            'episodeSha256': sha, 'preferredServer': 'new', 'recoveryForTaskId': task_id}
    existing = [t for t in order['tasks'] if t.get('recoveryForTaskId') == task_id or t['id'] == recovery_id]
    if existing and existing != [task]:
        raise ValueError('Different or duplicate recovery task already exists')
    if any(t['episodeSha256'] == sha and t['id'] not in (task_id, recovery_id) for t in order['tasks']):
        raise ValueError('Another task already covers the identical episode')
    for folder in (parent, target):
        if folder.exists() or folder.is_symlink(): checked(folder, True)
    for name, data in {**{str(target / n): b for n, b in copies.items()}, str(parent / 'selection.json'): selection_bytes}.items():
        path = Path(name)
        if (path.exists() or path.is_symlink()) and checked(path).read_bytes() != data:
            raise ValueError('Existing recovery copy differs')
        if existing and not path.is_file():
            raise ValueError('Appended recovery is missing an exact copied artifact')
    inputs = {str(p): digest(p) for p in [status_path, receipt_path, selection, *(batch / n for n in FILES)]}
    return {'task': task, 'copies': copies, 'selection': selection_bytes, 'inputs': inputs, 'existing': bool(existing)}


def recover(work, output_parent, task_ids=None, apply=False):
    work = checked(work, True); output_parent = checked(output_parent, True)
    if output_parent.resolve().is_relative_to(work.resolve()):
        raise ValueError('Recovery batches must be outside the Fleet evidence ledger')
    ids = list(ALLOWED if task_ids is None else task_ids)
    if not ids or len(set(ids)) != len(ids): raise ValueError('Unique authorized task IDs required')
    order_path = checked(work / 'order.json')

    def perform():
        original = order_path.read_bytes(); order = json.loads(original); fleet.validate_order(order)
        plans = [plan(work, output_parent, order, ident) for ident in ids]
        result = []
        for item in plans:
            task = item['task']; parent = Path(task['batchFolder']).parent; target = parent / 'batch'
            if apply and not item['existing']:
                parent.mkdir(mode=0o700, exist_ok=True); target.mkdir(mode=0o700, exist_ok=True)
                for path, data in [(target / name, value) for name, value in item['copies'].items()] + [(parent / 'selection.json', item['selection'])]:
                    if path.exists():
                        if checked(path).read_bytes() != data: raise ValueError('Recovery copy changed')
                    else: fleet.atomic_new(path, data)
                if any(digest(Path(p)) != sha for p, sha in item['inputs'].items()):
                    raise ValueError('Original failure evidence changed during recovery')
                updated = queue.append_task_bytes(original, task); fleet.validate_order(json.loads(updated))
                intent = {'schema': 'storage-failed-retake-recovery-v1', 'task': task, 'sourceInputs': item['inputs'],
                          'beforeOrderSha256': hashlib.sha256(original).hexdigest(),
                          'afterOrderSha256': hashlib.sha256(updated).hexdigest(), 'submittedDirectly': False}
                intent_path = parent / ('append-intent-' + intent['beforeOrderSha256'] + '.json')
                data = queue.encoded(intent)
                if intent_path.exists():
                    if checked(intent_path).read_bytes() != data: raise ValueError('Recovery intent changed')
                else: fleet.atomic_new(intent_path, data)
                queue.replace_exact(order_path, original, updated); original = updated
            result.append({'phase': 'already-queued' if item['existing'] else ('queued-recovery' if apply else 'would-queue-recovery'),
                           'task': task, 'submittedDirectly': False})
        return {'dryRun': not apply, 'recoveries': result, 'submittedDirectly': False}

    if not apply: return perform()
    lock_path = work / '.order-append.lock'
    if lock_path.is_symlink(): raise ValueError('Unsafe append lock')
    with open(lock_path, 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return perform()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--output-parent', type=Path, required=True)
    parser.add_argument('--task-id', action='append', choices=ALLOWED)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args(); os.umask(0o077)
    print(json.dumps(recover(args.work, args.output_parent, args.task_id, args.apply)), flush=True)


if __name__ == '__main__': main()
