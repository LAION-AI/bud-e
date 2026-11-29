"""Fresh private corpus status from actual catalogues, job ledgers and QA.

Read-only observations; never equate generated audio, passed turns, prepared
scripts or source reviews with a published episode. No job tokens are copied.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import tempfile
import urllib.request

import podcast_lesson_cache as cache

PRIVATE = Path('/mnt/md3/spirit/bude-podcast-production')
REPOS = (Path('/mnt/md3/spirit/bud-e-frontend'), Path('/mnt/md3/spirit/school-bud-e-frontend+'))
SITES = ('https://bud-e.ai', 'https://school.bud-e.ai')


def read(path):
    return json.loads(Path(path).read_bytes())


def catalogue(value):
    if not isinstance(value.get('subjects'), list):
        raise ValueError('Catalogue subjects missing')
    paths = {}
    for subject in value['subjects']:
        for module in subject['modules']:
            for path in module['paths']:
                ident = '/'.join((subject['key'], module['key'], path['key']))
                if ident in paths:
                    raise ValueError('Duplicate catalogue path')
                paths[ident] = path.get('podcast')
    active = {key: metadata for key, metadata in paths.items() if isinstance(metadata, dict) and metadata.get('language') == 'de'}
    return {'totalLearningPaths': len(paths), 'activeGermanPodcastMetadata': len(active),
            'errors': value.get('errors'), 'warnings': value.get('warnings'),
            'scannedAt': value.get('scannedAt'), 'podcasts': active}


def observe_sites(fetch):
    observations = {}
    for site in SITES:
        try:
            result = catalogue(fetch(site + '/api/learning-paths?reload=1'))
            observations[site] = {'verified': True, **result}
        except (OSError, ValueError, KeyError, TypeError) as error:
            observations[site] = {'verified': False, 'errorClass': type(error).__name__, 'error': str(error)}
    values = list(observations.values())
    both = all(x['verified'] for x in values)
    same = both and values[0]['podcasts'] == values[1]['podcasts']
    # A metadata count is not a fresh full-file or playback test.
    summary = {'bothCataloguesVerified': both, 'germanPodcastMetadataMatches': same,
               'activeOnBothSites': len(set(values[0]['podcasts']) & set(values[1]['podcasts'])) if both else None,
               'publicAssetBytesReverified': False}
    for value in observations.values():
        value.pop('podcasts', None)
    return {'sites': observations, **summary}


def producer(work):
    order = read(work / 'order.json'); status = read(work / 'status.json')
    rows = {x['id']: x for x in status.get('tasks', [])}
    groups = {'newOriginalLessons': [], 'newLessonTurnRetakes': [], 'legacyRetakes': []}
    for task in order['tasks']:
        name = 'newOriginalLessons' if task['kind'] == 'lesson' else ('newLessonTurnRetakes' if task.get('reviewKind') == 'lesson-turn-retake' else 'legacyRetakes')
        groups[name].append(task)
    result = {'observedStatusUpdatedAt': status.get('updatedAt'), 'totalTasks': len(order['tasks']), 'groups': {}}
    for name, tasks in groups.items():
        counts = Counter(rows.get(task['id'], {}).get('state', 'not-reported') for task in tasks)
        present = sum(all((work / 'tasks' / task['id'] / part).is_file() for part in
                          ('materialized.json', 'original.mp3', 'report.json')) for task in tasks)
        result['groups'][name] = {'tasks': len(tasks), 'producerStates': dict(counts), 'materializedArtifactsPresent': present}
    result['servers'] = {key: {'jobs': value.get('jobs'), 'max_queue': value.get('max_queue')}
                         for key, value in status.get('servers', {}).items()}
    result['serverErrors'] = status.get('serverErrors')
    active = []
    for task in order['tasks']:
        row = rows.get(task['id'], {})
        path = work / 'tasks' / task['id'] / 'status.json'
        if row.get('state') not in ('running', 'queued') or not path.is_file():
            continue
        value = read(path)
        active.append({'taskId': task['id'], 'server': row.get('server'), 'state': row['state'],
                       **{key: value[key] for key in ('phase', 'message', 'selected_turns', 'speech_turns', 'worker_seconds', 'heartbeat_at') if key in value}})
    result['activeJobPhases'] = active
    return result


def qa(workspace):
    phases = Counter(); current = Counter(); exact = flagged = 0; errors = []
    worker_status = read(workspace / 'status.json') if (workspace / 'status.json').is_file() else {}
    active = worker_status.get('active')
    helpers = {name: cache.digest(cache.HERE / name) for name in cache.HELPERS}
    for state_path in sorted(workspace.glob('*/state.json')):
        try:
            state = read(state_path); phase = state.get('phase', 'unknown')
            if phase == 'running' and state_path.parent.name != active:
                phase = 'interrupted-resumable'
            phases[phase] += 1
            if phase == 'error-backoff':
                errors.append({'taskId': state_path.parent.name, 'errorClass': state.get('errorClass'), 'error': state.get('error'), 'retryAfter': state.get('retryAfter')})
            for key in ('retakeQueueError', 'montagePlannerError'):
                if state.get(key):
                    errors.append({'taskId': state_path.parent.name, 'step': key, 'error': state[key]})
            review_path = state.get('reviewPath')
            if phase not in ('reviewed-exact', 'needs-turn-resolution') or not review_path:
                continue
            result_path = Path(review_path)
            result = read(result_path); identity = read(result_path.parent / 'cache-key.json')
            if cache.digest(result_path) != state.get('reviewSha256') or identity.get('helpers') != helpers:
                current['stale-or-changed-proof'] += 1; continue
            kind = 'original' if result.get('schema') == 'new-lesson-segment-review-v1' else 'retake'
            current[kind + '-reviewed'] += 1
            current[kind + '-' + phase] += 1
            exact += state.get('exactTurns', 0); flagged += state.get('flaggedTurns', 0)
        except (OSError, ValueError, KeyError, TypeError) as error:
            errors.append({'taskId': state_path.parent.name, 'errorClass': type(error).__name__, 'error': str(error)})
    return {'workspace': str(workspace), 'workerPhases': dict(phases), 'currentHelperProofs': dict(current),
            'workerStatusObservedAt': worker_status.get('updatedAt'), 'activeTaskAtThatObservation': active,
            'currentProofExactTurns': exact, 'currentProofFlaggedTurns': flagged, 'errors': errors,
            'scope': 'Per-turn diagnostics; not whole-audio release approval.', 'humanListeningReview': False}


def production_plans(workspace):
    rows = []; errors = []
    for plan_path in sorted((workspace / 'montage-plans').glob('*/plan.json')):
        try:
            plan = read(plan_path)
            row = {'taskId': plan['taskId'], 'lessonId': plan['lessonId'], 'candidateCoverage': plan['candidateCoverage'],
                   'requiredSpeechTurns': plan['requiredSpeechTurns'], 'unresolvedSourceTurns': plan['unresolvedSourceTurns'],
                   'phase': 'needs-source-turns' if plan['unresolvedSourceTurns'] else 'complete-choices-awaiting-preflight'}
            progress = plan_path.parent / 'assembly-progress.json'
            if progress.is_file():
                state = read(progress); row.update({k: state[k] for k in ('phase', 'assemblyStatePath', 'activationRetryAfter',
                                                                       'diagnosticReason', 'resumeHint') if k in state})
                for key in ('error', 'activationError', 'activationRollbackError', 'activationLaunchError'):
                    if state.get(key): errors.append({'taskId': plan['taskId'], 'step': key, 'error': state[key]})
            for name in ('assembly-launch-error.json', 'activation-launch-error.json'):
                path = plan_path.parent / name
                if path.is_file():
                    errors.append({'taskId': plan['taskId'], 'step': name, **read(path), 'meaning': 'Last recorded launch error; inspect progress timestamp for recovery.'})
            rows.append(row)
        except (OSError, ValueError, KeyError, TypeError) as error:
            errors.append({'taskId': plan_path.parent.name, 'errorClass': type(error).__name__, 'error': str(error)})
    return {'counts': dict(Counter(row['phase'] for row in rows)), 'lessons': rows, 'errors': errors,
            'meaning': 'Only a published receipt plus both real catalogue entries constitutes delivery.'}


def aggregate(work, workspace, fetch):
    scripts = []
    for repo in REPOS:
        registry = read(repo / 'docs/podcast-rollout-de.json')
        scripts.append({'repository': str(repo), 'registeredPaths': len(registry['paths']),
                        'existingGermanScripts': sum(isinstance(p.get('script'), str) and (repo / p['script']).is_file() for p in registry['paths']),
                        'unpublishedRegisteredPaths': sum(p.get('status') != 'published' for p in registry['paths']),
                        'unpublishedScriptsExisting': sum(p.get('status') != 'published' and isinstance(p.get('script'), str) and
                                                          (repo / p['script']).is_file() for p in registry['paths'])})
    return {'schema': 'german-podcast-corpus-status-v2', 'updatedAt': datetime.now(timezone.utc).isoformat(),
            'liveCatalogues': observe_sites(fetch), 'scriptInventory': scripts, 'producer': producer(work),
            'newLessonQA': qa(workspace), 'productionPlans': production_plans(workspace),
            'englishProductionPolicy': 'Deferred until all 313 German podcasts are live on both sites.',
            'meaning': 'Generation, per-turn QA and active live metadata are deliberately separate. No new publication is inferred from audio or ASR.'}


def save(path, value):
    fd, temporary = tempfile.mkstemp(prefix='.corpus-status-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, required=True); parser.add_argument('--qa-workspace', type=Path, required=True)
    args = parser.parse_args(); os.umask(0o077)
    for path in (args.work, args.qa_workspace):
        if path.is_symlink() or not path.is_dir() or not path.resolve().is_relative_to(PRIVATE) or path.stat().st_mode & 0o077:
            parser.error('Private production directories required')
    def fetch(url):
        with urllib.request.urlopen(url, timeout=25) as response:
            return json.load(response)
    result = aggregate(args.work, args.qa_workspace, fetch)
    target = args.work / 'full-corpus-status.json'
    if target.is_file():
        old = read(target)
        if old.get('schema') != result['schema']:
            archive = args.work / ('full-corpus-status-before-resume-' + cache.digest(target)[:16] + '.json')
            if not archive.exists():
                fd = os.open(archive, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, 'wb') as stream: stream.write(target.read_bytes())
    save(target, result)
    print(json.dumps({'updatedAt': result['updatedAt'], 'activeOnBothSites': result['liveCatalogues']['activeOnBothSites'],
                      'producer': result['producer']['groups'], 'currentQA': result['newLessonQA']['currentHelperProofs']}))


if __name__ == '__main__': main()
