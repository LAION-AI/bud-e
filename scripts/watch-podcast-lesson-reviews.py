"""Single-step, private lesson-review orchestrator; never submit or publish.

Each invocation runs at most one stage. Use a separately prepared immutable
configuration and independent hash pins. Interrupted running stages are held,
not retried automatically. No service is installed or started by this file.
"""
import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PRIVATE = Path('/mnt/md3/spirit/bude-podcast-production').resolve()
PYTHON = PRIVATE/'audio-cleanup-20261115/venv/bin/python'
PARAKEET = PRIVATE/'audio-cleanup-20261115/parakeet-int8'
WHISPER = Path('/var/lib/bude-podcast-production/atommodell-20261109/asr-model/models--Systran--faster-whisper-small/snapshots/536b0662742c02347bc0e980a01041f333bce120')


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE/filename)
    obj = importlib.util.module_from_spec(spec); spec.loader.exec_module(obj)
    return obj


binding_tool = load('lesson_watcher_binding', 'create-new-lesson-binding.py')
audit = load('lesson_watcher_audit', 'audit-new-lesson-whole-audio.py')
gate = load('lesson_watcher_gate', 'stage-new-lesson-gate.py')


def read(path): return json.loads(Path(path).read_bytes())
def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    path = Path(path)
    temp = path.with_name(path.name + '.pending')
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.flush(); os.fsync(stream.fileno())
    os.replace(temp, path)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)


def confined_file(value, parent, basename):
    path = Path(value).resolve(strict=True)
    if not path.is_relative_to(parent.resolve(strict=True)) or path.name != basename or not path.is_file():
        raise ValueError('Unexpected diagnostic output path')
    return path


def run_limited(command):
    args = ['systemd-run', '--quiet', '--wait', '--pipe', '--collect', '-p', 'MemoryMax=4G',
            '-p', 'CPUQuota=150%', '-p', 'WorkingDirectory='+str(HERE.parent), *map(str, command)]
    result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=7200, check=False)
    if result.returncode:
        raise ValueError('Diagnostic subprocess failed; inspect private diagnostics')
    try: return json.loads(result.stdout.decode().splitlines()[-1])
    except (ValueError, IndexError, UnicodeError) as error: raise ValueError('Invalid diagnostic output') from error


def tick(config, workspace, config_sha, runner=run_limited):
    """Run at most one stage. Caller must hold the watcher orchestration lock."""
    work = Path(config['fleetWork']); task_id = config['taskId']
    if not isinstance(task_id, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,100}', task_id):
        raise ValueError('Invalid lesson task ID')
    prep, selection, pins_path = (Path(config[k]) for k in ('preparation', 'selection', 'pins'))
    pins = read(pins_path)
    # This is the real builder, which checks receipt, materialization, source,
    # mapping, editorial record, selection, order, duplicates and report.
    binding = binding_tool.build(work, task_id, prep, selection, pins)
    order = read(work/'order.json')
    task = next(t for t in order['tasks'] if t['id'] == task_id)
    if task.get('kind') != 'lesson': raise ValueError('Not a lesson')
    batch = Path(task['batchFolder'])
    taskdir = Path(workspace)/task_id
    taskdir.mkdir(mode=0o700, exist_ok=True)
    state_path = taskdir/'state.json'
    state = read(state_path) if state_path.exists() else {'phase':'new', 'configSha256':config_sha}
    if state.get('configSha256') != config_sha:
        raise ValueError('Configuration changed; create a separate workspace')
    if state['phase'].startswith('running-'):
        return {'phase':'interrupted-held', 'releaseApproved':False}
    if state['phase'] in ('held', 'error'):
        return {'phase':state['phase'], 'releaseApproved':False}
    binding_path = taskdir/'binding.json'
    if state['phase'] == 'new':
        fd = os.open(binding_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as f:
            json.dump(binding, f, ensure_ascii=False, indent=2); f.flush(); os.fsync(f.fileno())
        save(state_path, {'phase':'bound', 'configSha256':config_sha, 'bindingSha256':digest(binding_path)})
        return {'phase':'bound', 'releaseApproved':False}
    if not binding_path.is_file() or digest(binding_path) != state['bindingSha256'] or read(binding_path) != binding:
        raise ValueError('Binding or underlying evidence changed')
    base = [str(PYTHON)]
    model_args = ['--whisper-model', str(WHISPER), '--parakeet-model', str(PARAKEET)]
    phase = state['phase']
    if phase == 'bound':
        command = base + [str(HERE/'review-new-lesson-fleet.py'), str(batch), '--binding', str(binding_path), *model_args]
        running = 'running-segment'
    elif phase == 'segment':
        segment = Path(state['segmentPath'])
        if digest(segment) != state['segmentSha256']: raise ValueError('Segment evidence changed')
        audit.check_segment(batch, binding, segment)
        command = base + [str(HERE/'audit-new-lesson-whole-audio.py'), str(batch), '--binding', str(binding_path), '--segment-review', str(segment), *model_args]
        running = 'running-whole'
    elif phase == 'whole':
        segment, whole = Path(state['segmentPath']), Path(state['wholePath'])
        if digest(segment) != state['segmentSha256'] or digest(whole) != state['wholeSha256']:
            raise ValueError('Diagnostic evidence changed')
        rows = [x for x in read(prep)['batches'] if x.get('batchFolder') == str(batch)]
        if len(rows) != 1: raise ValueError('Preparation ambiguity')
        command = base + [str(HERE/'watch-podcast-lesson-reviews.py'), '--verify-internal', str(batch), str(binding_path), str(segment), str(whole), str(selection), rows[0]['reviewArtifact']]
        running = 'running-verify'
    else: raise ValueError('Unexpected watcher state')
    pending = {**state, 'phase':running}
    save(state_path, pending)
    try:
        payload = runner(command)
        # Recheck immutable provenance after each subprocess.
        if binding_tool.build(work, task_id, prep, selection, read(pins_path)) != binding:
            raise ValueError('Inputs changed during diagnostic')
        if phase == 'bound':
            segment = confined_file(Path(payload['output'])/'results.json', batch/'private-lesson-reviews', 'results.json')
            if payload.get('segmentAsrPassed') is False and payload.get('passed') is False:
                data = read(segment)
                if data.get('schema') != 'new-lesson-segment-review-v1' or data.get('segmentAsrPassed') is not False:
                    raise ValueError('Invalid held segment diagnostic')
                save(state_path, {**state, 'phase':'held', 'segmentPath':str(segment),
                                  'segmentSha256':digest(segment), 'releaseApproved':False,
                                  'holdReason':'Segment ASR has unresolved discrepancies; inspect individual turns.'})
                return {'phase':'held', 'releaseApproved':False}
            audit.check_segment(batch, binding, segment)
            if payload.get('segmentAsrPassed') is not True or payload.get('passed') is not False:
                raise ValueError('Segment diagnostic did not pass')
            updated = {**state, 'phase':'segment', 'segmentPath':str(segment), 'segmentSha256':digest(segment)}
        elif phase == 'segment':
            whole = confined_file(payload['audit'], batch/'private-whole-audio-audits', 'audit.json')
            data = read(whole)
            if payload.get('diagnosticPassed') is not True or payload.get('releaseApproved') is not False or data.get('schema') != 'new-lesson-whole-audio-v1' or data.get('segmentReviewSha256') != state['segmentSha256'] or data.get('bindingSha256') != state['bindingSha256']:
                raise ValueError('Whole-audio diagnostic did not pass')
            updated = {**state, 'phase':'whole', 'wholePath':str(whole), 'wholeSha256':digest(whole)}
        else:
            if payload.get('diagnosticConsistent') is not True or payload.get('releaseApproved') is not False:
                raise ValueError('Independent consistency check failed')
            updated = {**state, 'phase':'held', 'releaseApproved':False,
                       'holdReason':'No authenticated ASR or editorial identity, human listening, or enabled staging approval'}
        save(state_path, updated)
        return {'phase':updated['phase'], 'releaseApproved':False}
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError, subprocess.TimeoutExpired):
        save(state_path, {**state, 'phase':'error', 'releaseApproved':False})
        return {'phase':'error', 'releaseApproved':False}


def main():
    if len(sys.argv) == 8 and sys.argv[1] == '--verify-internal':
        print(json.dumps(gate.verify_whole_audit(*sys.argv[2:]), ensure_ascii=False)); return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--workspace', type=Path, required=True)
    args = parser.parse_args()
    for path in (args.config, args.workspace):
        if path.is_symlink() or not path.exists() or not path.resolve().is_relative_to(PRIVATE) or path.stat().st_mode & 0o077:
            parser.error('Config and workspace must be private and in production storage')
    if not args.config.is_file() or not args.workspace.is_dir() or args.config.parent.stat().st_mode & 0o077:
        parser.error('Private config file and existing workspace required')
    config = read(args.config)
    for key in ('fleetWork', 'preparation', 'selection', 'pins'):
        path = Path(config[key])
        if not path.is_absolute() or path.is_symlink() or not path.exists() or not path.resolve().is_relative_to(PRIVATE) or path.stat().st_mode & 0o077:
            parser.error('All configured inputs must exist in private production storage')
    if args.workspace.resolve().is_relative_to(Path(config['fleetWork']).resolve()):
        parser.error('Workspace must be outside fleet work')
    os.umask(0o077)
    fd = os.open(PRIVATE/'.lesson-review-watcher.lock', os.O_RDWR|os.O_CREAT, 0o600)
    with os.fdopen(fd, 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
        print(json.dumps(tick(config, args.workspace, digest(args.config)), ensure_ascii=False))


if __name__ == '__main__': main()
