"""Build a private fleet-task patch proposal, never alter an order or submit.

Runs the live 50-path read-only gate. A proposal is a snapshot, not a lock or
permission to submit: recheck all inputs and duplicates when applying it.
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


prepare = load('bridge_prepare', 'prepare-podcast-new-batches.py')
fleet = load('bridge_fleet', 'podcast_fleet.py')
PRIVATE = Path('/mnt/md3/spirit/bude-podcast-production').resolve()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def proposal(preparation_path, work, repos, gate_result):
    """Read-only validation. No order data except task fields leave this function."""
    if gate_result.get('gateOpen') is not True or gate_result.get('publicCataloguesVerified') is not True:
        raise ValueError('Live gate closed')
    prep = prepare.read(preparation_path)
    rows = prep.get('batches')
    if not isinstance(rows, list) or not 1 <= len(rows) <= 1000:
        raise ValueError('Invalid preparation')
    work = Path(work)
    order = prepare.read(work / 'order.json')
    fleet.validate_order(order)
    tasks = order.get('tasks')
    if not isinstance(tasks, list):
        raise ValueError('Invalid order tasks')
    used_ids = {x['id'] for x in tasks}
    used_folders = {str(Path(x['batchFolder']).resolve()) for x in tasks}
    used_hashes = {x['episodeSha256'] for x in tasks}
    if len(used_folders) != len(tasks) or len(used_hashes) != len(tasks):
        raise ValueError('Order contains duplicate resolved folder or episode')
    # The submission ledger is aggregate: task identities and digests live in
    # per-task files. Scan both; never emit their contents or secret fields.
    ledger = work / 'state/submission.json'
    if not ledger.is_file() or not isinstance(prepare.read(ledger), dict):
        raise ValueError('Existing fleet ledger required')
    task_root = work / 'tasks'
    if not task_root.is_dir():
        raise ValueError('Fleet task ledger directory required')
    for directory in task_root.iterdir():
        if directory.is_symlink() or not directory.is_dir() or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,100}', directory.name):
            raise ValueError('Unexpected task ledger entry')
        used_ids.add(directory.name)
        for name in ('submission.local.json', 'receipt.local.json'):
            file = directory / name
            if file.exists():
                record = prepare.read(file)
                digest = record.get('digest') if isinstance(record, dict) else None
                if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
                    raise ValueError('Invalid task ledger digest')
                used_hashes.add(digest)
    choices = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('Invalid prepared batch')
        folder = Path(row.get('batchFolder', ''))
        if (not folder.is_absolute() or folder.is_symlink() or not folder.is_dir() or
                folder.resolve().parent != Path(preparation_path).resolve().parent or folder.stat().st_mode & 0o077):
            raise ValueError('Unsafe prepared folder')
        mapping = prepare.read(folder / 'mapping.json')
        if not isinstance(mapping, list) or len(mapping) != 1 or not isinstance(mapping[0], dict):
            raise ValueError('Invalid lesson mapping')
        m = mapping[0]
        choices.append({'id': row.get('id'), 'reviewed': True, 'reviewerId': row.get('reviewerId'),
                        'sourceSha256': m.get('sourceSha256'), 'scriptSha256': m.get('scriptSha256'),
                        'reviewArtifact': row.get('reviewArtifact'), 'reviewArtifactSha256': row.get('reviewArtifactSha256')})
    selection = {'language': 'de', 'bestOf': 8, 'requested': len(choices), 'paths': choices}
    rebuilt = prepare.prepare(selection, repos, lambda: gate_result)
    if any('registryEntrySha256' not in row for row in rows) and prep.get('registrySha256') != rebuilt['registrySha256']:
        raise ValueError('Registry changed since preparation')
    result, evidence = [], []
    for row, expected in zip(rows, rebuilt['batches']):
        folder = Path(row['batchFolder'])
        episode_path, mapping_path = folder / 'episode.json', folder / 'mapping.json'
        if any(p.is_symlink() or not p.is_file() or p.stat().st_mode & 0o077 for p in (episode_path, mapping_path)):
            raise ValueError('Unsafe batch files')
        episode_hash = sha(episode_path)
        if (('registryEntrySha256' in row and row['registryEntrySha256'] != expected['registryEntrySha256']) or
                row.get('episodeSha256') != episode_hash or prepare.read(episode_path) != expected['episode'] or
                prepare.read(mapping_path) != expected['mapping'] or any(row.get(k) != expected[k] for k in ('id', 'reviewerId', 'reviewArtifact', 'reviewArtifactSha256'))):
            raise ValueError('Preparation, episode, mapping or review changed')
        if any((folder / n).exists() for n in ('receipt.local.json', 'submission.local.json', 'original.mp3', 'report.json', 'abandoned.local.json')):
            raise ValueError('Batch already has production artifacts')
        ident = 'lesson-' + hashlib.sha256(row['id'].encode()).hexdigest()
        normalized_folder = str(folder.resolve())
        if ident in used_ids or normalized_folder in used_folders or episode_hash in used_hashes:
            raise ValueError('Duplicate task ID, directory or episode')
        used_ids.add(ident); used_folders.add(normalized_folder); used_hashes.add(episode_hash)
        result.append({'id': ident, 'kind': 'lesson', 'batchFolder': normalized_folder, 'episodeSha256': episode_hash})
        evidence.append({'id': ident, 'lessonId': row['id'], 'mappingSha256': sha(mapping_path),
                         'sourceSha256': expected['mapping'][0]['sourceSha256'],
                         'scriptSha256': expected['mapping'][0]['scriptSha256'],
                         'reviewArtifactSha256': row['reviewArtifactSha256']})
    return {'schema': 'new-lesson-fleet-patch-proposal-v1', 'tasks': result,
            'evidence': evidence,
            'preparationSha256': sha(preparation_path), 'orderSha256': sha(work / 'order.json'),
            'ledgerSha256': sha(ledger), 'applied': False,
            'limitations': ['Snapshot only; revalidate immediately before applying', 'Editorial identity is asserted, not authenticated']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preparation', type=Path, required=True)
    parser.add_argument('--fleet-work', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True, help='New private directory')
    args = parser.parse_args()
    for path in (args.preparation, args.fleet_work):
        if not path.exists() or not path.resolve().is_relative_to(PRIVATE):
            parser.error('Inputs must exist in private production storage')
    target = args.output.absolute()
    if (not target.resolve().is_relative_to(PRIVATE) or target.exists() or target.is_symlink() or not target.parent.is_dir()
            or target.resolve().is_relative_to(args.fleet_work.resolve())
            or target.resolve().is_relative_to(args.preparation.resolve().parent)):
        parser.error('Output must be a new directory inside private production storage')
    if args.preparation.is_symlink() or not args.preparation.is_file() or args.preparation.stat().st_mode & 0o077:
        parser.error('Preparation must be a private regular file')
    os.umask(0o077)
    gate = prepare.live_gate()
    result = proposal(args.preparation, args.fleet_work, prepare.REPOS, gate)
    if proposal(args.preparation, args.fleet_work, prepare.REPOS, gate) != result:
        raise ValueError('Inputs changed while building proposal')
    os.mkdir(target, 0o700)
    fd = os.open(target / 'proposal.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print(json.dumps({'proposal': str(target / 'proposal.json'), 'tasks': len(result['tasks']), 'applied': False}))


if __name__ == '__main__': main()
