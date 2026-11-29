"""Restartable serial offline QA of all existing new German Fleet jobs.

No direct job submissions or learning-path prose edits. Explicit production
flags may run the fresh verifier's immutable public asset installer and the
podcast-only activation path, only after full positive provenance/DSP/ASR
checks and actual both-site HTTP/browser verification. Original bindings
are rebuilt from the authored preparation. Retakes
reconstruct their exact original provenance. Real discrepancies are actionable
holds, not terminal worker failures. All attempts and errors remain private.
An explicit exact-retake flag appends unique unchanged-source jobs; Fleet alone
handles API submission, queue admission and the unchanged client rate ledger.
Run as a constrained system service; children share the global ASR lock.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

import podcast_lesson_cache as cache

HERE = Path(__file__).resolve().parent
PRIVATE = Path('/mnt/md3/spirit/bude-podcast-production')
PYTHON = PRIVATE / 'audio-cleanup-20261115/venv/bin/python'
WHISPER = Path('/var/lib/bude-podcast-production/atommodell-20261109/asr-model/models--Systran--faster-whisper-small/snapshots/536b0662742c02347bc0e980a01041f333bce120')
PARAKEET = PRIVATE / 'audio-cleanup-20261115/parakeet-int8'
PRIORITY = ('lesson-retake-schall-sicherheit-revision-003', 'lesson-retake-schall-final-revisions-003')
FAILURE_POLICY = 'deterministic-holds-v1'


class ReviewHold(ValueError):
    """Unchanged inputs cannot resolve this validation failure by retrying."""

    def __init__(self, phase, message):
        super().__init__(message)
        self.phase = phase


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


bootstrap = load('qa_resume_bootstrap', 'orchestrate-new-lesson-reviews.py')
retake = load('qa_resume_retake', 'review-new-lesson-retakes.py')
binding = bootstrap.binding


def read(path):
    return json.loads(Path(path).read_bytes())


def utc():
    return datetime.now(timezone.utc).isoformat()


def atomic(path, value):
    path = Path(path)
    fd, temporary = tempfile.mkstemp(prefix='.state-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def private(path, directory=False):
    path = Path(path)
    if (not path.is_absolute() or path.is_symlink() or not path.exists() or
            not path.resolve().is_relative_to(PRIVATE) or path.stat().st_mode & 0o077 or
            (directory and not path.is_dir()) or (not directory and not path.is_file())):
        raise ValueError('Expected private production ' + ('directory' if directory else 'file'))
    return path


def engine():
    # Actual model bytes are hashed by every reviewer, before and after ASR.
    # The queue scheduler uses stat changes to invalidate its completed status.
    result = {name: cache.digest(HERE / name) for name in cache.HELPERS}
    result['create-new-lesson-binding.py'] = cache.digest(HERE / 'create-new-lesson-binding.py')
    # Retry scheduler errors after a storage repair, without invalidating the
    # original reviewers' unchanged ASR/model/clip evidence identities.
    for name in ('run-podcast-review.py', 'podcast_review_storage.py'):
        result[name] = cache.digest(HERE / name)
    for folder in (WHISPER, PARAKEET):
        for path in sorted(folder.rglob('*')):
            if path.is_file():
                info = path.stat(); result[str(path)] = [info.st_size, info.st_mtime_ns]
    return hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()


def task_key(work, task, engine_sha):
    batch = private(task['batchFolder'], True)
    paths = [batch / n for n in ('episode.json', 'mapping.json', 'report.json', 'original.mp3')]
    paths += [work / 'tasks' / task['id'] / n for n in ('receipt.local.json', 'materialized.json')]
    if task['kind'] == 'retake':
        paths.append(batch / 'provenance.json')
    else:
        mapping = read(batch / 'mapping.json')[0]
        for repo in retake.review.REPOS:
            paths.extend(repo / mapping[k] for k in ('sourceFile', 'script'))
    value = {'task': task, 'engine': engine_sha, 'inputs': {str(p): cache.digest(p) for p in paths}}
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def original_config(work, task, directory):
    """Fresh additive evidence bundle, never rewriting old snapshots/receipts."""
    batch = Path(task['batchFolder']); match = re.fullmatch(r'lesson-batches-([0-9]{3})', batch.parent.name)
    if not match:
        raise ValueError('Unrecognized original preparation folder')
    number = match.group(1)
    prep = private(batch.parent / 'preparation.json')
    selection = private(work / ('production-selection-' + number + '.json'))
    proposal_path = private(PRIVATE / ('lesson-proposal-' + number) / 'proposal.json')
    proposal_prep = proposal_preparation(prep, selection, proposal_path)
    entry = {name: {'path': str(path), 'sha256': cache.digest(path)} for name, path in
             (('preparation', proposal_prep), ('selection', selection), ('proposal', proposal_path))}
    current = read(work / 'order.json')
    identified = bootstrap.identify(entry, work, current)
    found = [item for item in identified if item[0] == task['id']]
    if len(found) != 1:
        raise ValueError('Original task is not in source-bound proposal')
    _, _, selection, proposal_baseline, baseline_kind = found[0]
    evidence = directory / 'source-evidence'
    if (evidence / 'config.json').exists():
        config = read(private(evidence / 'config.json'))
    else:
        # A crash during bootstrap leaves an incomplete attempt, not a repaired
        # snapshot. Use a new directory and preserve the interrupted evidence.
        if evidence.exists():
            evidence = directory / ('source-evidence-' + str(time.time_ns()))
        config = bootstrap.bootstrap(work, task['id'], prep, selection, evidence,
                                     proposal_baseline, baseline_kind)
    result = binding.build(work, task['id'], prep, selection, read(config['pins']))
    target = evidence / 'binding.json'
    cache.immutable(target, result)
    return config, target


def proposal_preparation(prep, selection, proposal_path):
    """Link a migrated preparation to its exact, immutable legacy proposal.

    Only the existing entry-pin migration is additive. The current preparation
    still goes through binding.build, including fresh source/registry/receipt
    validation; no legacy hash is substituted for the current preparation.
    """
    proposal = read(proposal_path)
    expected = proposal.get('preparationSha256')
    if cache.digest(prep) == expected:
        return prep
    current = read(prep)
    migration = current.get('registryScopeMigration')
    if (not isinstance(migration, dict) or set(migration) != {
            'schema', 'legacyPreparationSha256', 'selectionSha256',
            'proposalSha256', 'legacyRegistrySha256'} or
            migration.get('schema') != 'registry-entry-pin-migration-v1' or
            migration.get('legacyPreparationSha256') != expected or
            migration.get('selectionSha256') != cache.digest(selection) or
            migration.get('proposalSha256') != cache.digest(proposal_path)):
        raise ReviewHold('held-provenance', 'Proposal preparation differs without a matching additive migration')
    legacy_path = hash_lookup(expected, (PRIVATE / 'preparation-backups').glob('*.json'))
    legacy = read(legacy_path)
    rows = current.get('batches')
    if (not isinstance(rows, list) or not rows or any(not isinstance(row, dict) or
            not re.fullmatch(r'[0-9a-f]{64}', str(row.get('registryEntrySha256', ''))) for row in rows)):
        raise ReviewHold('held-provenance', 'Migrated preparation lacks exact registry entry pins')
    restored = {key: value for key, value in current.items() if key != 'registryScopeMigration'}
    restored['batches'] = [{key: value for key, value in row.items() if key != 'registryEntrySha256'} for row in rows]
    if (restored != legacy or migration.get('legacyRegistrySha256') != legacy.get('registrySha256')):
        raise ReviewHold('held-provenance', 'Preparation migration changed more than registry entry pins')
    return legacy_path


def hash_lookup(expected, candidates):
    matches = []
    for candidate in sorted(set(map(Path, candidates))):
        if candidate.is_file() and not candidate.is_symlink() and cache.digest(candidate) == expected:
            private(candidate); matches.append(candidate)
    if not matches:
        raise ReviewHold('held-provenance', 'Missing exact provenance artifact ' + str(expected))
    # Equal byte copies are not ambiguous identities; use a stable exact path.
    return matches[0]


def retake_config(work, task, directory):
    batch = Path(task['batchFolder']); provenance = read(private(batch / 'provenance.json'))
    order = read(work / 'order.json')
    source = [t for t in order['tasks'] if t['id'] == provenance['sourceTaskId']]
    if len(source) != 1 or source[0]['kind'] != 'lesson':
        raise ValueError('Retake original missing')
    original_batch = Path(source[0]['batchFolder'])
    group = original_batch.parent.name.removeprefix('lesson-batches-')
    roots = [PRIVATE / ('lesson-proposal-' + group) / 'reviews', batch.parent,
             PRIVATE / 'lesson-orchestrator-work-010-041' / source[0]['id'],
             original_batch / 'private-lesson-reviews', directory.parent / source[0]['id']]
    roots = list(dict.fromkeys(p for p in roots if p.is_dir()))
    bindings = [p for root in roots for p in root.rglob('binding.json')]
    pins = [p for root in roots for p in root.rglob('*pins*.json')]
    # A selection's byte identity, not its filename, is the provenance anchor
    # (e.g. wellen-retake-zeitgrenze-002.json has no "selection" in its name).
    selections = [p for root in roots for p in root.rglob('*.json')]
    binding_path = hash_lookup(provenance['sourceBindingSha256'], bindings)
    source_pins = hash_lookup(provenance['pinsSha256'], pins)
    source_selection = private(work / ('production-selection-' + group + '.json'))
    if cache.digest(source_selection) != provenance['sourceSelectionSha256']:
        raise ValueError('Source selection changed')
    segment = hash_lookup(provenance['segmentReviewSha256'],
                          (original_batch / 'private-lesson-reviews').glob('*/results.json'))
    selected = hash_lookup(provenance['selectionSha256'], selections)
    baseline = private(work / 'local-model-fingerprint-v1.json')
    td = work / 'tasks' / task['id']
    manifest = private(td / 'materialized.json')
    # Pin the immutable logical prefix through this task. V2 snapshots permit
    # legitimate future receipts for previously unsubmitted earlier tasks,
    # while keeping every already present receipt hash and task row immutable.
    position = next(i for i, row in enumerate(order['tasks']) if row['id'] == task['id'])
    prefix = {**order, 'tasks': order['tasks'][:position + 1]}
    prefix_bytes = bootstrap.encoded(prefix); prefix_sha = hashlib.sha256(prefix_bytes).hexdigest()
    receipts = {row['id']: cache.digest(work / 'tasks' / row['id'] / 'receipt.local.json')
                if (work / 'tasks' / row['id'] / 'receipt.local.json').is_file() else None for row in prefix['tasks']}
    snapshot = {'schema': 'fleet-receipt-snapshot-v2', 'orderSha256': prefix_sha, 'receipts': receipts}
    receipt_bytes = bootstrap.encoded(snapshot); receipt_sha = hashlib.sha256(receipt_bytes).hexdigest()
    snapshot_dir = directory / ('retake-snapshot-v2-' + prefix_sha + '-' + receipt_sha)
    snapshot_dir.mkdir(mode=0o700, exist_ok=True)
    for name, data in (('order.json', prefix_bytes), ('receipts.json', receipt_bytes)):
        target = snapshot_dir / name
        if target.exists():
            if target.read_bytes() != data: raise ValueError('Retake snapshot changed')
        else:
            bootstrap.write_new(target, data)
    snapshot_pins = {'orderSha256': prefix_sha, 'orderSnapshotPath': str(snapshot_dir / 'order.json'),
                     'receiptSnapshotPath': str(snapshot_dir / 'receipts.json'), 'receiptSnapshotSha256': receipt_sha}
    binding.validate_order_snapshot(work, snapshot_pins)
    paths = {'episodeSha256': batch / 'episode.json', 'mappingSha256': batch / 'mapping.json',
             'provenanceSha256': batch / 'provenance.json', 'audioSha256': batch / 'original.mp3',
             'reportSha256': batch / 'report.json', 'materializedSha256': manifest,
             'retakeReceiptSha256': td / 'receipt.local.json',
             'retakeIntentSha256': td / 'materialization.local.json', 'retakeOrderSha256': snapshot_dir / 'order.json',
             'retakeReceiptSnapshotSha256': snapshot_dir / 'receipts.json'}
    pin_value = {k: cache.digest(v) for k, v in paths.items()}
    pin_value.update(retakeOrderSnapshotPath=str(snapshot_dir / 'order.json'), retakeReceiptSnapshotPath=str(snapshot_dir / 'receipts.json'))
    pin_path = directory / ('retake-pins-v2-' + prefix_sha + '-' + receipt_sha + '.json')
    cache.immutable(pin_path, pin_value)
    config = {'original_batch': str(original_batch), 'original_binding': str(binding_path),
              'original_segment': str(segment), 'retake_selection': str(selected),
              'source_fleet_work': str(work), 'source_task_id': source[0]['id'],
              'source_pins': str(source_pins), 'source_selection': str(source_selection),
              'retake_batch': str(batch), 'retake_fleet_work': str(work),
              'retake_task_id': task['id'], 'retake_manifest': str(manifest),
              'retake_pins': str(pin_path), 'retake_pins_sha256': cache.digest(pin_path),
              'model_baseline': str(baseline), 'model_baseline_sha256': cache.digest(baseline)}
    args_path = directory / ('retake-args-' + cache.digest(pin_path) + '.json')
    cache.immutable(args_path, config)
    return config, args_path


def command_for(work, task, directory):
    if task['kind'] == 'lesson':
        config, binding_path = original_config(work, task, directory)
        return [str(PYTHON), str(HERE / 'run-podcast-review.py'), 'original', task['batchFolder'],
                '--binding', str(binding_path), '--whisper-model', str(WHISPER),
                '--parakeet-model', str(PARAKEET), '--resume'], {'binding': str(binding_path), **config}
    config, args_path = retake_config(work, task, directory)
    command = [str(PYTHON), str(HERE / 'run-podcast-review.py'), 'retake', '--selective', '--resume']
    for key, value in config.items():
        command += ['--' + key.replace('_', '-'), value]
    return command, {'retakeArgsPath': str(args_path), **config}


def review_priority(work):
    path = work / 'priority.local.json'
    if not path.exists(): return []
    value = read(private(path))
    names = value.get('tasks')
    if (value.get('version') != 1 or not isinstance(names, list) or
            any(not isinstance(n, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,100}', n) for n in names) or
            len(set(names)) != len(names)):
        raise ValueError('Invalid explicit local review priorities')
    return names


def ordered(tasks, local_priority=()):
    priorities = list(dict.fromkeys([*local_priority, *PRIORITY]))
    def key(task):
        ident = task['id']
        return (0, priorities.index(ident)) if ident in priorities else (1 if task['kind'] == 'retake' else 2, 0)
    return sorted(tasks, key=key)


def logged_hold(log):
    """Preserve the actual validator failure instead of rerunning bad audio."""
    tail = private(log).read_bytes()[-6000:].decode(errors='replace')
    if re.search(r'^ValueError: Unverified audio outside retake timeline\s*$', tail, re.MULTILINE):
        return ReviewHold('held-audio-timeline',
                          'Unverified audio outside retake timeline; source-bound timeline/audio correction required')
    if re.search(r'^(?:podcast_review_storage\.)?CacheEvidenceConflict:', tail, re.MULTILINE):
        return ReviewHold('held-cache-conflict',
                          'Saved evidence genuinely differs; originals preserved and explicit repair required')
    return None


def run(command, log, progress):
    latest = None
    with open(log, 'ab', buffering=0) as stream:
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=stream, close_fds=True)
        try:
            for raw in child.stdout:
                stream.write(raw)
                try:
                    value = json.loads(raw)
                except (ValueError, UnicodeError):
                    continue
                latest = value
                if value.get('progress'):
                    progress(value)
            code = child.wait()
        except BaseException:
            child.terminate()
            try: child.wait(timeout=15)
            except subprocess.TimeoutExpired: child.kill(); child.wait()
            raise
    if code:
        tail = Path(log).read_bytes()[-6000:].decode(errors='replace')
        if 'BlockingIOError' in tail or 'Resource temporarily unavailable' in tail:
            raise BlockingIOError('Shared ASR lock is busy')
        hold = logged_hold(log)
        if hold:
            raise hold
        raise RuntimeError('Review subprocess failed with exit ' + str(code) + '; see ' + str(log))
    if not isinstance(latest, dict) or not latest.get('output'):
        raise ValueError('Review did not emit a result')
    return latest


def result_status(task, payload):
    directory = private(payload['output'], True)
    result_path = private(directory / 'results.json')
    result = read(result_path)
    if not result.get('reviewFingerprint') or result.get('parakeetWindowingAlgorithm') != retake.fleet.asr.WINDOWING_ALGORITHM:
        raise ValueError('Fresh current-window evidence required')
    if task['kind'] == 'lesson':
        if result.get('schema') != 'new-lesson-segment-review-v1':
            raise ValueError('Unexpected original review schema')
        passed = sum(row.get('passed') is True for row in result['turns'])
        total = len(result['turns'])
    else:
        if result.get('schema') != 'new-lesson-turn-retake-selective-review-v1':
            raise ValueError('Unexpected retake review schema')
        passed = sum(row.get('diagnosticPassed') is True for row in result['turnProofs'])
        total = len(result['turnProofs'])
    return {'phase': 'reviewed-exact' if passed == total else 'needs-turn-resolution',
            'reviewPath': str(result_path), 'reviewSha256': cache.digest(result_path),
            'exactTurns': passed, 'flaggedTurns': total - passed, 'totalTurns': total,
            'releaseApproved': False}


def report(work, workspace, tasks, active=None):
    rows = []
    for task in tasks:
        state = workspace / task['id'] / 'state.json'
        value = read(state) if state.is_file() else {'phase': 'pending-qa' if (work / 'tasks' / task['id'] / 'materialized.json').exists() else 'awaiting-audio'}
        if value.get('phase') == 'running' and task['id'] != active:
            value = {**value, 'phase': 'interrupted-resumable'}
        rows.append({'taskId': task['id'], 'kind': task['kind'], **value})
    summary = {'schema': 'new-lesson-qa-status-v1', 'updatedAt': utc(), 'active': active,
               'counts': dict(Counter(row['phase'] for row in rows)), 'tasks': rows,
               'releaseApproved': False, 'humanListeningReview': False,
               'scope': 'Offline QA only; exact/flagged turn counts are not published lessons.'}
    atomic(workspace / 'status.json', summary)
    return summary


def published_sources(workspace):
    """Only actual both-site release receipts with unchanged source metadata."""
    result = {}
    for state_path in (workspace / 'assemblies').glob('*/*/state.json'):
        try:
            state = read(state_path)
            if state.get('phase') != 'published':
                continue
            path = Path(state['publishedReceiptPath']); receipt = read(path)
            if (cache.digest(path) != state['publishedReceiptSha256'] or
                    receipt.get('schema') != 'published-new-lesson-receipt-v1' or receipt.get('bothSitesVerified') is not True):
                continue
            source = receipt['sourceFile']
            if not isinstance(source, str) or not source.startswith('learning-paths/'):
                continue
            files = [repo / source for repo in retake.review.REPOS]
            if any(not p.resolve().is_relative_to((repo / 'learning-paths').resolve()) or
                   cache.digest(p) != receipt['publishedSourceSha256'] or read(p).get('podcast') != receipt['metadata']
                   for p, repo in zip(files, retake.review.REPOS)):
                continue
            result[receipt['taskId']] = {'path': str(path), 'sha256': state['publishedReceiptSha256']}
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return result


def tick(work, workspace, runner=run, only=None, retry_held=False):
    order = read(private(work / 'order.json')); binding.fleet.validate_order(order)
    tasks = [t for t in order['tasks'] if t.get('kind') == 'lesson' or t.get('reviewKind') == 'lesson-turn-retake']
    engine_sha = engine()
    published = published_sources(workspace)
    for task in ordered(tasks, review_priority(work)):
        if only and task['id'] != only:
            continue
        source_id = task['id'] if task['kind'] == 'lesson' else read(Path(task['batchFolder']) / 'provenance.json')['sourceTaskId']
        if source_id in published:
            directory = workspace / task['id']; directory.mkdir(mode=0o700, exist_ok=True)
            state_path = directory / 'state.json'; state = read(state_path) if state_path.exists() else {}
            phase = 'published' if task['kind'] == 'lesson' else 'covered-by-published-lesson'
            if state.get('phase') != phase:
                atomic(state_path, {**state, 'phase': phase, 'publishedLessonTaskId': source_id,
                                    'publishedReceipt': published[source_id], 'updatedAt': utc()})
            continue
        if not (work / 'tasks' / task['id'] / 'materialized.json').is_file():
            continue
        directory = workspace / task['id']; directory.mkdir(mode=0o700, exist_ok=True)
        private(directory, True)
        state_path = directory / 'state.json'
        state = read(state_path) if state_path.exists() else {}
        try:
            key = task_key(work, task, engine_sha)
            if state.get('inputKey') == key:
                if state.get('phase') in ('reviewed-exact', 'needs-turn-resolution'):
                    result = private(state['reviewPath'])
                    if cache.digest(result) != state['reviewSha256']:
                        raise ValueError('Completed review changed')
                    continue
                if state.get('phase', '').startswith('held-') and not retry_held:
                    continue
                if (state.get('phase') == 'error-backoff' and state.get('log') and
                        Path(state['log']).is_file() and not retry_held):
                    hold = logged_hold(state['log'])
                    if hold:
                        raise hold
                # Revisit only old failed setup attempts once under this policy;
                # completed ASR evidence above is never invalidated by scheduling.
                if (state.get('retryAfter', 0) > time.time() and not retry_held and
                        (state.get('phase') != 'error-backoff' or state.get('failurePolicy') == FAILURE_POLICY)):
                    continue
            attempt = int(state.get('attempts', 0)) + 1 if state.get('inputKey') == key else 1
            state = {'taskId': task['id'], 'inputKey': key, 'attempts': attempt, 'phase': 'preparing', 'updatedAt': utc(),
                     'releaseApproved': False, 'failurePolicy': FAILURE_POLICY}
            atomic(state_path, state)
            command, evidence = command_for(work, task, directory)
            log = directory / ('attempt-%04d-%d.log' % (attempt, time.time_ns()))
            state.update(phase='running', evidence=evidence, log=str(log), startedAt=utc())
            atomic(state_path, state); report(work, workspace, tasks, task['id'])

            def progress(value):
                state.update(progress=value, updatedAt=utc()); atomic(state_path, state)
                report(work, workspace, tasks, task['id'])

            payload = runner(command, log, progress)
            if task_key(work, task, engine_sha) != key or engine() != engine_sha:
                raise ValueError('Task inputs or review engine changed during QA')
            state.update(result_status(task, payload), finishedAt=utc(), updatedAt=utc())
            state.pop('retryAfter', None)
        except BlockingIOError:
            state.update(phase='waiting-shared-asr-lock', retryAfter=time.time() + 30, updatedAt=utc())
        except bootstrap.MissingPrefixReceipt as error:
            state.update(phase='waiting-prefix-receipt', error=str(error), retryAfter=time.time() + 120, updatedAt=utc())
        except ReviewHold as error:
            state.update(phase=error.phase, errorClass=type(error).__name__, error=str(error), updatedAt=utc(),
                         failurePolicy=FAILURE_POLICY,
                         resumeHint='Correct the pinned inputs, or explicitly recheck with --task-id TASK --once --retry-held; no validation is bypassed')
            state.pop('retryAfter', None)
        except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
            delay = min(3600, 30 * 2 ** min(int(state.get('attempts', 1)) - 1, 7))
            state.update(phase='error-backoff', errorClass=type(error).__name__, error=str(error),
                         retryAfter=time.time() + delay, updatedAt=utc())
        atomic(state_path, state)
        report(work, workspace, tasks)
        print(json.dumps({'taskId': task['id'], 'phase': state['phase'], 'updatedAt': utc()}), flush=True)
        return state
    summary = report(work, workspace, tasks)
    return {'phase': 'idle', 'counts': summary['counts']}


def plan_one_montage(work, workspace, runner=subprocess.run, preferred_task=None):
    """Each finished QA update advances its source's candidate choices once.

    This is deliberately separate from QA acceptance and never publishes. A
    missing group or failed planner remains visible and is retried with backoff.
    """
    variants = work / 'editorial-audio-variants-v1.json'
    variant_sha = cache.digest(variants) if variants.is_file() else None
    states = sorted(workspace.glob('*/state.json'), key=lambda p: (p.parent.name != preferred_task, str(p)))
    for state_path in states:
        state = read(state_path)
        if state.get('phase') not in ('reviewed-exact', 'needs-turn-resolution'):
            continue
        if (state.get('montagePlannedForReviewSha256') == state.get('reviewSha256') and
                state.get('montageVariantIndexSha256') == variant_sha):
            continue
        if state.get('montageRetryAfter', 0) > time.time():
            continue
        evidence = state.get('evidence', {})
        source_id = evidence.get('source_task_id', evidence.get('taskId'))
        if not re.fullmatch(r'lesson-[0-9a-f]{64}', str(source_id)):
            continue
        parent = workspace / 'montage-plans'; parent.mkdir(mode=0o700, exist_ok=True)
        output = parent / source_id
        command = [str(PYTHON), str(HERE / 'plan-reviewed-lesson-choices.py'), '--work', str(work),
                   '--qa-workspace', str(workspace), '--task-id', source_id, '--output', str(output)]
        try:
            result = runner(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=180, check=False)
            if result.returncode:
                raise ValueError(result.stderr.decode(errors='replace')[-3000:])
            payload = json.loads(result.stdout.decode().splitlines()[-1])
            plan_path = output / 'plan.json'; plan = read(plan_path)
            if payload.get('taskId') != source_id or plan.get('taskId') != source_id or plan.get('preflightPassed') is not False:
                raise ValueError('Invalid montage candidate plan')
            state.update(montagePlannedForReviewSha256=state['reviewSha256'], montageVariantIndexSha256=variant_sha,
                         montagePlanPath=str(plan_path),
                         montageCandidateCoverage=plan['candidateCoverage'], montageRequiredTurns=plan['requiredSpeechTurns'],
                         montageUnresolvedSourceTurns=plan['unresolvedSourceTurns'])
            state.pop('montagePlannerError', None); state.pop('montageRetryAfter', None)
        except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
            state.update(montagePlannerError=str(error), montageRetryAfter=time.time() + 300)
        atomic(state_path, state)
        return


def assemble_one_montage(work, workspace, runner=subprocess.run):
    """Advance one complete private montage through actual verification stages."""
    parent = workspace / 'assemblies'; parent.mkdir(mode=0o700, exist_ok=True)
    published = published_sources(workspace)
    for plan_path in sorted((workspace / 'montage-plans').glob('*/plan.json')):
        plan = read(plan_path)
        if plan.get('taskId') in published:
            continue
        if plan.get('unresolvedSourceTurns') or not plan.get('choicesPath'):
            continue
        launch_error = plan_path.parent / 'assembly-launch-error.json'
        if launch_error.is_file() and read(launch_error).get('retryAfter', 0) > time.time():
            continue
        command = [str(PYTHON), str(HERE / 'advance-reviewed-lesson-assembly.py'), '--plan', str(plan_path),
                   '--work', str(work), '--output-parent', str(parent)]
        result = runner(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=7500, check=False)
        if result.returncode:
            failure = {'updatedAt': utc(), 'phase': 'launch-error-backoff', 'retryAfter': time.time() + 300,
                       'error': result.stderr.decode(errors='replace')[-3000:]}
            atomic(launch_error, failure); atomic(plan_path.parent / 'assembly-progress.json', failure)
            continue
        payload = json.loads(result.stdout.decode().splitlines()[-1])
        atomic(plan_path.parent / 'assembly-progress.json', {'updatedAt': utc(), **payload})
        if payload.get('phase') == 'error-backoff' and payload.get('retryAfter', 0) > time.time():
            continue
        if str(payload.get('phase', '')).startswith('held-'):
            continue
        if payload.get('phase') not in ('assets-ready-awaiting-metadata', 'published'):
            return


def activate_one_montage(work, workspace, runner=subprocess.run):
    """Only fully verified single-lesson assets may reach metadata activation."""
    for plan_path in sorted((workspace / 'montage-plans').glob('*/plan.json')):
        progress_path = plan_path.parent / 'assembly-progress.json'
        if not progress_path.is_file():
            continue
        progress = read(progress_path)
        if progress.get('phase') != 'assets-ready-awaiting-metadata' or progress.get('activationRetryAfter', 0) > time.time():
            continue
        command = [str(PYTHON), str(HERE / 'activate-verified-lesson.py'), '--plan', str(plan_path),
                   '--state', progress['assemblyStatePath'], '--driver-pin', str(workspace / 'tools/driver-pin.json'), '--work', str(work)]
        result = runner(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=1200, check=False)
        if result.returncode:
            failure = {'updatedAt': utc(), 'error': result.stderr.decode(errors='replace')[-3000:]}
            atomic(plan_path.parent / 'activation-launch-error.json', failure)
            atomic(progress_path, {**progress, 'activationLaunchError': failure['error'], 'activationRetryAfter': time.time() + 300})
            continue
        payload = json.loads(result.stdout.decode().splitlines()[-1])
        atomic(progress_path, {'updatedAt': utc(), **payload})
        return


def queue_one_source_exact_retake(work, workspace, runner=subprocess.run):
    """Append at most one uncovered exact-text replacement job, never API-submit."""
    parent = workspace / 'source-exact-retakes'; parent.mkdir(mode=0o700, exist_ok=True)
    published = published_sources(workspace)
    for state_path in sorted(workspace.glob('lesson-*/state.json')):
        state = read(state_path); evidence = state.get('evidence', {})
        if evidence.get('taskId') in published:
            continue
        if state.get('phase') != 'needs-turn-resolution' or not evidence.get('taskId'):
            continue
        if state.get('sourceExactRetakesForReviewSha256') == state.get('reviewSha256') or state.get('retakeQueueRetryAfter', 0) > time.time():
            continue
        command = [str(PYTHON), str(HERE / 'queue-source-exact-lesson-retakes.py'), '--work', str(work),
                   '--state', str(state_path), '--output-parent', str(parent)]
        try:
            result = runner(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=300, check=False)
            if result.returncode:
                raise ValueError(result.stderr.decode(errors='replace')[-3000:])
            payload = json.loads(result.stdout.decode().splitlines()[-1])
            if payload.get('phase') not in ('no-uncovered-failed-turns', 'existing-identical-episode', 'queued-source-exact-retake', 'held-source-timeline-mismatch'):
                raise ValueError('Invalid exact-source retake queue result')
            state.update(sourceExactRetakesForReviewSha256=state['reviewSha256'], sourceExactRetakeQueueResult=payload)
            state.pop('retakeQueueError', None); state.pop('retakeQueueRetryAfter', None)
        except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
            state.update(retakeQueueError=str(error), retakeQueueRetryAfter=time.time() + 300)
        atomic(state_path, state)
        return


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--workspace', type=Path, required=True)
    parser.add_argument('--interval', type=float, default=5)
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--task-id')
    parser.add_argument('--retry-held', action='store_true', help='Explicitly recheck one held/failed task without bypassing any validator; requires --task-id and --once')
    parser.add_argument('--plan-montages', action='store_true', help='Continuously prepare private complete contribution candidates; never publish')
    parser.add_argument('--assemble-montages', action='store_true', help='Advance complete choices through real ASR and immutable flat-asset verification; never activate metadata')
    parser.add_argument('--queue-source-exact-retakes', action='store_true', help='Append unique source-exact jobs only for failed original turns with no existing covering retake; never API-submit')
    parser.add_argument('--activate-verified-lessons', action='store_true', help='Activate only complete freshly verified single lessons with both-site HTTP and real playback checks')
    args = parser.parse_args(); os.umask(0o077); retake.check_limits()
    if args.retry_held and (not args.task_id or not args.once):
        parser.error('--retry-held requires --task-id and --once')
    work = private(args.work, True); workspace = private(args.workspace, True)
    if workspace.resolve().is_relative_to(work.resolve()):
        parser.error('QA workspace must be separate from immutable Fleet job evidence')
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', OMP_NUM_THREADS='2',
                      OPENBLAS_NUM_THREADS='2', MKL_NUM_THREADS='2')
    with open(PRIVATE / '.new-lesson-qa-worker.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        while True:
            try:
                result = tick(work, workspace, only=args.task_id, retry_held=args.retry_held)
                if args.plan_montages or args.assemble_montages or args.activate_verified_lessons:
                    plan_one_montage(work, workspace, preferred_task=result.get('taskId'))
                if args.assemble_montages or args.activate_verified_lessons:
                    assemble_one_montage(work, workspace)
                if args.activate_verified_lessons:
                    activate_one_montage(work, workspace)
                if args.queue_source_exact_retakes:
                    queue_one_source_exact_retake(work, workspace)
                if args.once:
                    print(json.dumps(result), flush=True); return
            except (OSError, ValueError, KeyError, TypeError) as error:
                atomic(workspace / 'worker-error.json', {'updatedAt': utc(), 'errorClass': type(error).__name__,
                                                       'error': str(error), 'retryAfter': time.time() + 60})
                print(json.dumps({'phase': 'worker-error', 'errorClass': type(error).__name__}), flush=True)
                if args.once: raise
                time.sleep(60)
            time.sleep(max(1, min(args.interval, 60)))


if __name__ == '__main__':
    main()
