"""One-time private legacy preparation migration; never submit or publish.

Before registry changes, an operator pins the old preparation and selection
hashes and supplies an unused private backup path outside the batch directory.
No lesson, episode, mapping, order, receipt or job is changed. The preserved
backup is authoritative for idempotent verification and interrupted retries.
"""
import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('migration_prepare', HERE / 'prepare-podcast-new-batches.py')
prepare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepare)
PRIVATE = Path('/mnt/md3/spirit/bude-podcast-production')


def sha(data): return hashlib.sha256(data).hexdigest()


def rebuild(old_bytes, selection_bytes, proposal_bytes, preparation_path, repos, expected_count=4):
    """Reconstruct every batch from its reviewed source, without writing."""
    old, selection = json.loads(old_bytes), json.loads(selection_bytes)
    rows = old.get('batches')
    if (not isinstance(rows, list) or len(rows) != expected_count or
            any(not isinstance(row, dict) or 'registryEntrySha256' in row for row in rows)):
        raise ValueError('Not the expected unmigrated preparation')
    registry_sha = old.get('registrySha256')
    if not re.fullmatch(r'[0-9a-f]{64}', str(registry_sha)):
        raise ValueError('Invalid legacy registry hash')
    for repo in repos:
        if sha((repo / 'docs/podcast-rollout-de.json').read_bytes()) != registry_sha:
            raise ValueError('Legacy registry changed in at least one repository')
    gate = old.get('phaseGate')
    if not isinstance(gate, dict) or gate.get('gateOpen') is not True or gate.get('publicCataloguesVerified') is not True:
        raise ValueError('Legacy preparation lacks the passed phase gate')
    rebuilt = prepare.prepare(selection, repos, lambda: gate)
    if rebuilt['registrySha256'] != registry_sha or len(rebuilt['batches']) != len(rows):
        raise ValueError('Selection or registry no longer reconstructs preparation')
    proposal = json.loads(proposal_bytes)
    evidence, tasks = proposal.get('evidence'), proposal.get('tasks')
    if (proposal.get('schema') != 'new-lesson-fleet-patch-proposal-v1' or
            proposal.get('preparationSha256') != sha(old_bytes) or
            not isinstance(evidence, list) or len(evidence) != expected_count or
            not isinstance(tasks, list) or len(tasks) != expected_count):
        raise ValueError('Prior fleet proposal does not bind legacy preparation')
    if (any(not isinstance(x, dict) or not isinstance(x.get('id'), str) for x in evidence + tasks) or
            len({x['id'] for x in evidence}) != expected_count or len({x['id'] for x in tasks}) != expected_count):
        raise ValueError('Invalid or duplicate proposal evidence')
    evidence_by_id = {x['id']: x for x in evidence}
    tasks_by_id = {x['id']: x for x in tasks}
    parent = Path(preparation_path).resolve().parent
    seen = set(); migrated = []
    for row, expected in zip(rows, rebuilt['batches']):
        if set(row) != {'id', 'batchFolder', 'episodeSha256', 'reviewerId', 'reviewArtifact', 'reviewArtifactSha256'}:
            raise ValueError('Unexpected legacy batch fields')
        folder = Path(row['batchFolder'])
        if (not folder.is_absolute() or folder.is_symlink() or not folder.is_dir() or
                folder.resolve().parent != parent or folder.stat().st_mode & 0o077 or folder.resolve() in seen):
            raise ValueError('Unsafe or duplicate batch directory')
        seen.add(folder.resolve())
        if any(row.get(k) != expected[k] for k in ('id', 'reviewerId', 'reviewArtifact', 'reviewArtifactSha256')):
            raise ValueError('Reviewed selection does not match legacy preparation')
        task_id = 'lesson-' + hashlib.sha256(row['id'].encode()).hexdigest()
        e, task = evidence_by_id.get(task_id, {}), tasks_by_id.get(task_id, {})
        mapping = expected['mapping'][0]
        if (e.get('lessonId') != row['id'] or e.get('sourceSha256') != mapping['sourceSha256'] or
                e.get('scriptSha256') != mapping['scriptSha256'] or e.get('reviewArtifactSha256') != row['reviewArtifactSha256'] or
                task.get('kind') != 'lesson' or task.get('batchFolder') != str(folder) or
                task.get('episodeSha256') != row['episodeSha256']):
            raise ValueError('Prior proposal does not match prepared lesson')
        for name in ('episode', 'mapping'):
            path = folder / (name + '.json')
            if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
                raise ValueError('Unsafe batch file')
            data = path.read_bytes()
            if json.loads(data) != expected[name]:
                raise ValueError('Prepared episode or mapping changed')
            if name == 'episode' and sha(data) != row['episodeSha256']:
                raise ValueError('Episode hash changed')
            if name == 'mapping' and sha(data) != e.get('mappingSha256'):
                raise ValueError('Mapping hash differs from prior fleet proposal')
        migrated.append({**row, 'registryEntrySha256': expected['registryEntrySha256']})
    return {**old, 'batches': migrated, 'registryScopeMigration': {
        'schema': 'registry-entry-pin-migration-v1', 'legacyPreparationSha256': sha(old_bytes),
        'selectionSha256': sha(selection_bytes), 'proposalSha256': sha(proposal_bytes), 'legacyRegistrySha256': registry_sha}}


def migrate(preparation_path, selection_path, proposal_path, expected_old_sha, expected_selection_sha, expected_proposal_sha, backup_path, repos, expected_count=4):
    """Write exclusive legacy backup, then atomically replace preparation."""
    path, selection_path, proposal_path, backup = map(Path, (preparation_path, selection_path, proposal_path, backup_path))
    if (path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077 or path.parent.stat().st_mode & 0o077 or
            selection_path.is_symlink() or not selection_path.is_file() or selection_path.stat().st_mode & 0o077 or selection_path.parent.stat().st_mode & 0o077 or
            proposal_path.is_symlink() or not proposal_path.is_file() or proposal_path.stat().st_mode & 0o077 or proposal_path.parent.stat().st_mode & 0o077 or
            backup.is_symlink() or not backup.parent.is_dir() or backup.parent.stat().st_mode & 0o077 or
            backup.resolve().is_relative_to(path.parent.resolve())):
        raise ValueError('Unsafe preparation, selection or backup location')
    selection_bytes, proposal_bytes = selection_path.read_bytes(), proposal_path.read_bytes()
    if (not re.fullmatch(r'[0-9a-f]{64}', str(expected_old_sha)) or sha(selection_bytes) != expected_selection_sha or
            sha(proposal_bytes) != expected_proposal_sha):
        raise ValueError('Expected preparation, selection or proposal SHA invalid')
    current = path.read_bytes()
    if sha(current) == expected_old_sha:
        old_bytes = current
    elif backup.is_file() and sha(backup.read_bytes()) == expected_old_sha:
        old_bytes = backup.read_bytes()
    else:
        raise ValueError('Neither current preparation nor backup matches legacy SHA')
    migrated = rebuild(old_bytes, selection_bytes, proposal_bytes, path, repos, expected_count)
    encoded = (json.dumps(migrated, ensure_ascii=False, indent=2) + '\n').encode()
    if current == encoded:
        if not backup.is_file() or sha(backup.read_bytes()) != expected_old_sha:
            raise ValueError('Migrated preparation lacks its immutable backup')
        return {'status': 'already-migrated', 'legacySha256': expected_old_sha, 'preparationSha256': sha(current)}
    if current != old_bytes:
        raise ValueError('Current preparation is neither exact original nor reconstructed migration')
    if backup.exists():
        if not backup.is_file() or backup.stat().st_mode & 0o077 or backup.read_bytes() != old_bytes:
            raise ValueError('Existing backup differs or is unsafe')
    else:
        fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as out:
            out.write(old_bytes); out.flush(); os.fchmod(out.fileno(), 0o400); os.fsync(out.fileno())
    # Revalidate after backup before replacing any file.
    if (path.read_bytes() != old_bytes or selection_path.read_bytes() != selection_bytes or proposal_path.read_bytes() != proposal_bytes or
            rebuild(old_bytes, selection_bytes, proposal_bytes, path, repos, expected_count) != migrated):
        raise ValueError('Inputs changed during migration')
    fd, temp_name = tempfile.mkstemp(prefix='.registry-entry-migration-', dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, 'wb') as out:
            out.write(encoded); out.flush(); os.fsync(out.fileno())
        if (path.read_bytes() != old_bytes or selection_path.read_bytes() != selection_bytes or
                proposal_path.read_bytes() != proposal_bytes or
                rebuild(old_bytes, selection_bytes, proposal_bytes, path, repos, expected_count) != migrated):
            raise ValueError('Inputs changed immediately before migration')
        os.replace(temp_name, path)
        dfd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try: os.fsync(dfd)
        finally: os.close(dfd)
    finally:
        if os.path.exists(temp_name): os.unlink(temp_name)
    return {'status': 'migrated', 'legacySha256': expected_old_sha, 'preparationSha256': sha(encoded)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preparation', type=Path, required=True)
    parser.add_argument('--selection', type=Path, required=True)
    parser.add_argument('--proposal', type=Path, required=True)
    parser.add_argument('--legacy-sha256', required=True)
    parser.add_argument('--selection-sha256', required=True)
    parser.add_argument('--proposal-sha256', required=True)
    parser.add_argument('--backup', type=Path, required=True)
    args = parser.parse_args()
    for p in (args.preparation, args.selection, args.proposal, args.backup):
        if not p.is_absolute() or not p.resolve().is_relative_to(PRIVATE.resolve()):
            raise ValueError('All paths must be absolute private production paths')
    backup_root = PRIVATE / 'preparation-backups'
    if not args.backup.resolve().is_relative_to(backup_root.resolve()):
        raise ValueError('Backup must be in the dedicated private preparation-backups tree')
    with open(PRIVATE / '.fleet-retake-review.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = migrate(args.preparation, args.selection, args.proposal, args.legacy_sha256, args.selection_sha256,
                         args.proposal_sha256, args.backup, prepare.REPOS)
    print(json.dumps(result))


if __name__ == '__main__': main()
