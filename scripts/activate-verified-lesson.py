"""Activate one fully verified flat-asset podcast on both existing sites.

Uses only apply_patch for source edits, touches only podcast metadata, and
checks immutable full files on both sites before activation. Real playback,
seek/Range/download and both catalogues are checked after activation. A failed
post-check rolls back only this attempt's own exact metadata insertion.
No app build/restart, new route, synthesis request or human-listening claim.
"""
import argparse
import base64
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import time
import urllib.request

import podcast_lesson_cache as cache

HERE = Path(__file__).resolve().parent
PRIVATE = Path('/mnt/md3/spirit/bude-podcast-production')
PUBLIC = Path('/var/lib/bude-learning-audio')
REPOS = (Path('/mnt/md3/spirit/bud-e-frontend'), Path('/mnt/md3/spirit/school-bud-e-frontend+'))
SITES = ('https://bud-e.ai', 'https://school.bud-e.ai')
DENO = Path('/root/.deno/bin/deno')
BROWSER_PYTHON = PRIVATE / 'browser-qa-venv/bin/python'


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module); return module


assembly = load('activation_assembly', 'advance-reviewed-lesson-assembly.py')
candidate_tool = load('activation_candidate_snapshot', 'verify-new-lesson-mixed-candidate.py')


def read(path): return json.loads(Path(path).read_bytes())
def utc(): return datetime.now(timezone.utc).isoformat()
def sha(data): return hashlib.sha256(data).hexdigest()


def source_paths(source, repos=REPOS):
    if not isinstance(source, str) or not source.startswith('learning-paths/') or not source.endswith('.json'):
        raise ValueError('Unsafe learning-path source')
    result = []
    for repo in repos:
        path = repo / source
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to((repo / 'learning-paths').resolve()):
            raise ValueError('Missing or unsafe learning-path source')
        result.append(path)
    if len(result) != 2 or result[0].resolve() == result[1].resolve():
        raise ValueError('Two distinct repository sources required')
    return result


def insertion(original, metadata):
    value = json.loads(original)
    if 'podcast' in value:
        raise ValueError('Baseline already has podcast metadata')
    marker = '  "screens": ['
    text = original.decode()
    if text.count(marker) != 1 or text.splitlines().count(marker) != 1:
        raise ValueError('Unexpected source layout')
    replacement = '  "podcast": ' + json.dumps(metadata, ensure_ascii=False, indent=2).replace('\n', '\n  ') + ',\n' + marker
    updated = text.replace(marker, replacement).encode()
    after = json.loads(updated); actual = after.pop('podcast')
    if actual != metadata or after != value:
        raise ValueError('Metadata insertion changed lesson content')
    return updated, marker, replacement


def patch_for(paths, original, metadata, reverse=False):
    updated, marker, replacement = insertion(original, metadata)
    patch = ['*** Begin Patch']
    for path in paths:
        if reverse:
            patch.extend(['*** Update File: ' + str(path), '@@', *['-' + line for line in replacement.splitlines()], '+' + marker])
        else:
            patch.extend(['*** Update File: ' + str(path), '@@', '-' + marker, *['+' + line for line in replacement.splitlines()]])
    patch.append('*** End Patch')
    return ('\n'.join(patch) + '\n').encode(), updated


def driver(pin_path):
    pin = read(pin_path); executable = Path(pin['executable'])
    if executable.name != 'apply_patch' or not executable.resolve().is_file() or cache.digest(executable) != pin.get('binarySha256'):
        raise ValueError('Configured apply_patch driver missing or changed')
    return executable


def apply_metadata(paths, original, metadata, executable, runner=subprocess.run, reverse=False):
    _, updated = patch_for(paths, original, metadata)
    expected, target = (updated, original) if reverse else (original, updated)
    pending = []
    for path in paths:
        current = path.read_bytes()
        if current == target:
            continue
        if current != expected:
            raise ValueError('Source changed independently; preserving user changes')
        pending.append(path)
    if pending:
        patch, _ = patch_for(pending, original, metadata, reverse)
        result = runner([str(executable), patch.decode()], stdin=subprocess.DEVNULL, capture_output=True, timeout=60, check=False)
        if result.returncode:
            raise ValueError('Metadata apply_patch failed: ' + result.stderr.decode(errors='replace')[-1000:])
    if any(path.read_bytes() != target for path in paths):
        raise ValueError('Two-source metadata activation did not reconstruct')


def fetch(url, headers=None):
    request = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(request, timeout=45) as response:
        return response.status, dict(response.headers), response.read(), response.url


def verify_http(metadata, fetcher=fetch):
    observations = []
    for site in SITES:
        for key, suffix in (('src', 'mp3'), ('transcript', 'txt')):
            path = metadata[key]; match = re.fullmatch(r'/learning-audio/sha256-([0-9a-f]{64})\.' + suffix, path)
            if not match:
                raise ValueError('Only immutable content-addressed flat assets can activate')
            expected = match.group(1); status, headers, data, final = fetcher(site + path)
            headers = {k.lower(): v for k, v in headers.items()}
            if status != 200 or final != site + path or not data or sha(data) != expected:
                raise ValueError('Actual complete public asset differs on ' + site)
            if suffix == 'mp3':
                if headers.get('content-type') != 'audio/mpeg':
                    raise ValueError('Wrong public audio media type')
                ranged, rh, body, final = fetcher(site + path, {'Range': 'bytes=0-1023'})
                rh = {k.lower(): v for k, v in rh.items()}
                if (ranged != 206 or len(body) != 1024 or body != data[:1024] or final != site + path or
                        rh.get('content-range') != 'bytes 0-1023/' + str(len(data))):
                    raise ValueError('Actual Range bytes differ on ' + site)
            observations.append({'site': site, 'asset': path, 'sha256': expected, 'bytes': len(data), 'rangeVerified': suffix == 'mp3'})
    return observations


def verify_catalogues(lesson_id, metadata, fetcher=fetch):
    observed = []
    subject, module, key = lesson_id.split('/')
    for site in SITES:
        code, _, raw, _ = fetcher(site + '/api/learning-paths?reload=1')
        value = json.loads(raw)
        if code != 200 or value.get('errors') or value.get('warnings'):
            raise ValueError('Live catalogue errors on ' + site)
        matched = [path for s in value['subjects'] if s['key'] == subject for m in s['modules'] if m['key'] == module
                   for path in m['paths'] if path['key'] == key]
        if len(matched) != 1 or matched[0].get('podcast') != metadata:
            raise ValueError('Actual live podcast metadata does not match on ' + site)
        observed.append({'site': site, 'catalogueReloaded': True, 'metadataMatches': True, 'files': value.get('files')})
    return observed


def update_rollouts(runner=subprocess.run):
    for repo in REPOS:
        for command in ([str(DENO), 'run', '-A', 'scripts/plan-learning-podcasts.ts', '--write'],
                        [str(DENO), 'task', 'check-paths']):
            result = runner(command, cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, timeout=180, check=False)
            if result.returncode:
                raise ValueError('Rollout inventory or path validation failed in ' + str(repo))


def activate(plan_path, state_path, driver_pin, work):
    plan, state = read(plan_path), read(state_path); directory = state_path.parent
    if state.get('phase') == 'published':
        return state
    receipt_path = directory / 'published-receipt.json'
    if receipt_path.exists():
        # Recover an interruption after all real checks/receipt commit but
        # before the mutable scheduler state was advanced. Never overwrite the
        # successful immutable receipt or invent a new check timestamp.
        receipt = read(receipt_path)
        paths = source_paths(receipt['sourceFile'])
        browser_path = Path(receipt['browserProofPath'])
        browser_proof = read(browser_path)
        if (receipt.get('schema') != 'published-new-lesson-receipt-v1' or receipt.get('taskId') != plan['taskId'] or
                receipt.get('lessonId') != plan['lessonId'] or receipt.get('bothSitesVerified') is not True or
                any(cache.digest(path) != receipt['publishedSourceSha256'] or read(path).get('podcast') != receipt['metadata'] for path in paths) or
                cache.digest(browser_path) != receipt['browserProofSha256'] or
                browser_proof.get('schema') != 'published-lesson-browser-proof-v1' or
                len(browser_proof.get('observations', [])) != 4):
            raise ValueError('Existing publication receipt does not match actual current sources')
        verify_http(receipt['metadata']); verify_catalogues(plan['lessonId'], receipt['metadata'])
        state.update(phase='published', lastCompletePhase='published', metadataApplied=True, publicationVerified=True,
                     publishedAt=receipt['publishedAt'], publishedReceiptPath=str(receipt_path), publishedReceiptSha256=cache.digest(receipt_path))
        assembly.save(state_path, state)
        return {'taskId': plan['taskId'], 'assemblyStatePath': str(state_path), **state}
    if state.get('lastCompletePhase') != 'assets-ready-awaiting-metadata':
        raise ValueError('Actual fully verified flat assets required before activation')
    if state.get('activationRetryAfter', 0) > time.time():
        return state
    baseline_model = work / 'local-model-fingerprint-v1.json'
    key, identity = assembly.identity(plan_path, baseline_model)
    if key != state.get('inputKey') or read(directory / 'inputs.json') != identity:
        raise ValueError('Assembly inputs/helpers changed; rerun real verification')
    candidate_path = Path(state['candidateOutput']) / 'candidate.json'; post = Path(state['mp3Output']) / 'proof.json'
    _, _, record, _ = candidate_tool.snapshot_candidate(candidate_path, cache.digest(candidate_path), post, cache.digest(post))
    result = state['lastResult']; publication = result['publication']
    if result.get('candidateSha256') != cache.digest(candidate_path) or result.get('mp3Sha256') != record['mp3Sha256']:
        raise ValueError('Fresh candidate receipt does not match actual candidate bytes')
    assembly.finish('verify-and-install-flat-assets', result, {'metadataPatch': state['metadataPatch']})
    metadata = {**record['metadata'], 'src': '/learning-audio/' + publication['audio'], 'transcript': '/learning-audio/' + publication['transcript']}
    if metadata.get('language') != 'de' or not re.fullmatch(r'[a-z0-9][a-z0-9-]*\.mp3', metadata.get('filename', '')):
        raise ValueError('Unexpected activation metadata')
    mapping = read(Path(plan['batch']) / 'mapping.json')[0]; paths = source_paths(mapping['sourceFile'])
    binding = read(plan['sourceBindingPath']); baseline_path = directory / 'activation-source-baseline.json'
    if baseline_path.exists():
        snapshot = read(baseline_path); original = base64.b64decode(snapshot['bytesBase64'])
    else:
        data = [path.read_bytes() for path in paths]
        if data[0] != data[1] or sha(data[0]) != binding['sourceSha256']:
            raise ValueError('Changed or different original sources; preserving user changes')
        original = data[0]
        cache.immutable(baseline_path, {'sourceFile': mapping['sourceFile'], 'sourceSha256': sha(original),
                                     'bytesBase64': base64.b64encode(original).decode()})
    if sha(original) != binding['sourceSha256']:
        raise ValueError('Activation baseline differs from the verified lesson')
    expected_patch, updated = patch_for(paths, original, metadata)
    if sha(expected_patch) != publication['patchSha256'] or Path(state['metadataPatch']).read_bytes() != expected_patch:
        raise ValueError('Only the exact reconstructed podcast-only patch can activate')
    metadata_path = directory / 'activation-metadata.json'; cache.immutable(metadata_path, metadata)
    executable = driver(driver_pin); installed = False
    try:
        before_http = verify_http(metadata)
        apply_metadata(paths, original, metadata, executable); installed = True
        update_rollouts()
        catalogues = verify_catalogues(plan['lessonId'], metadata)
        after_http = verify_http(metadata)
        browser_proof = directory / ('browser-proof-' + str(time.time_ns()) + '.json')
        command = [str(BROWSER_PYTHON), str(HERE / 'verify-published-lesson-browser.py'), '--lesson-id', plan['lessonId'],
                   '--metadata', str(metadata_path), '--audio-sha256', record['artifacts']['audio.mp3'],
                   '--transcript-sha256', record['artifacts']['transcript.txt'], '--output', str(browser_proof)]
        browser = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=240, check=False)
        if browser.returncode:
            raise ValueError('Real playback/download verification failed: ' + browser.stderr.decode(errors='replace')[-1500:])
        proof = read(browser_proof)
        if proof.get('schema') != 'published-lesson-browser-proof-v1' or len(proof.get('observations', [])) != 4:
            raise ValueError('Four actual both-site desktop/mobile browser profiles required')
        catalogues = verify_catalogues(plan['lessonId'], metadata)
        receipt = {'schema': 'published-new-lesson-receipt-v1', 'publishedAt': utc(), 'taskId': plan['taskId'], 'lessonId': plan['lessonId'],
                   'sourceFile': mapping['sourceFile'], 'originalSourceSha256': sha(original), 'publishedSourceSha256': sha(updated),
                   'metadata': metadata, 'audioSha256': record['artifacts']['audio.mp3'], 'transcriptSha256': record['artifacts']['transcript.txt'],
                   'preActivationHttp': before_http, 'postActivationHttp': after_http, 'catalogues': catalogues,
                   'browserProofPath': str(browser_proof), 'browserProofSha256': cache.digest(browser_proof),
                   'metadataApplied': True, 'bothSitesVerified': True, 'humanListeningReview': False}
        cache.immutable(receipt_path, receipt)
        state.update(phase='published', lastCompletePhase='published', metadataApplied=True, publishedAt=receipt['publishedAt'],
                     publicationVerified=True, publishedReceiptPath=str(receipt_path), publishedReceiptSha256=cache.digest(receipt_path))
        state.pop('activationError', None); state.pop('activationRetryAfter', None)
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        if installed:
            try:
                apply_metadata(paths, original, metadata, executable, reverse=True)
                update_rollouts()
                for site in SITES: fetch(site + '/api/learning-paths?reload=1')
                state['activationRolledBack'] = True
            except (OSError, ValueError, subprocess.TimeoutExpired) as rollback:
                state['activationRollbackError'] = str(rollback)
        state.update(activationError=str(error), activationRetryAfter=time.time() + 300,
                     phase='assets-ready-awaiting-metadata', lastCompletePhase='assets-ready-awaiting-metadata',
                     metadataApplied=(True if all(path.read_bytes() == updated for path in paths) else
                                      False if all(path.read_bytes() == original for path in paths) else None))
    assembly.save(state_path, state)
    return {'taskId': plan['taskId'], 'assemblyStatePath': str(state_path), **state}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('plan', 'state', 'driver-pin', 'work'): parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args(); os.umask(0o077)
    for path in (args.plan, args.state, args.driver_pin, args.work):
        if path.is_symlink() or not path.exists() or not path.resolve().is_relative_to(PRIVATE):
            parser.error('Explicit private activation inputs required')
    print(json.dumps(activate(args.plan, args.state, args.driver_pin, args.work)), flush=True)


if __name__ == '__main__': main()
