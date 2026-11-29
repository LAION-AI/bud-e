"""Prepare private, reviewed German lesson batches; never submit or publish.

Selection JSON: {language: "de", bestOf: 8, paths: [{id, sourceSha256,
scriptSha256, reviewerId, reviewed: true, reviewArtifact, reviewArtifactSha256}]}.
Reviewer identity is an assertion,
not authenticated; review must be performed separately. The live 50-path gate
is run first. Output is a new private directory containing one batch per lesson,
not a fleet order. The phase gate itself performs read-only network requests.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys

REPOS = (Path('/mnt/md3/spirit/bud-e-frontend'), Path('/mnt/md3/spirit/school-bud-e-frontend+'))
GATE = REPOS[0] / 'scripts/podcast-new50-phase-gate.py'
PUBLIC = Path('/var/lib/bude-learning-audio')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def checked_path(repo, value, prefix):
    if not isinstance(value, str) or not value.startswith(prefix + '/'):
        raise ValueError('Path outside required tree')
    root = (repo / prefix).resolve()
    result = (repo / value).resolve()
    if not result.is_relative_to(root) or not result.is_file():
        raise ValueError('Missing or unsafe input path')
    return result


def registry_entry(repos, ident):
    """Pin the selected identity, not unrelated registry status/count churn.

    Status is mutable. A null-to-planned script transition is allowed, but a
    different effective script path remains part of the pinned identity.
    Every other entry field is retained, including future unknown fields.
    """
    if len(repos) != 2 or repos[0].resolve() == repos[1].resolve():
        raise ValueError('Two distinct repositories required')
    records = []
    for repo in repos:
        registry = read(repo / 'docs/podcast-rollout-de.json')
        if registry.get('language') != 'de' or registry.get('bestOf') != 8:
            raise ValueError('Invalid registry')
        rows = registry.get('paths')
        if not isinstance(rows, list) or any(not isinstance(r, dict) or not isinstance(r.get('id'), str) for r in rows):
            raise ValueError('Invalid registry paths')
        ids = [r['id'] for r in rows]
        if len(set(ids)) != len(ids) or ids.count(ident) != 1:
            raise ValueError('Missing or duplicate registry ID')
        record = rows[ids.index(ident)]
        effective = record.get('script') or record.get('plannedScript')
        if not isinstance(effective, str) or not effective:
            raise ValueError('Missing registered script')
        stable = {k: v for k, v in record.items() if k not in ('status', 'script')}
        stable['_effectiveScript'] = effective
        records.append((record, stable))
    if records[0][1] != records[1][1]:
        raise ValueError('Selected registry entries differ between repositories')
    serialized = json.dumps(records[0][1], ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
    return records[0][0], sha(serialized)


def live_gate():
    result = subprocess.run([sys.executable, str(GATE)], capture_output=True, timeout=60, check=False)
    if result.returncode != 0:
        raise ValueError('The existing 50-path phase gate did not pass')
    try:
        data = json.loads(result.stdout)
    except (ValueError, UnicodeError) as error:
        raise ValueError('Invalid phase gate output') from error
    if data.get('gateOpen') is not True or data.get('publicCataloguesVerified') is not True:
        raise ValueError('Incomplete phase gate result')
    return data


def prepare(selection, repos, gate):
    """Pure preparation with injected gate for tests; no filesystem writes."""
    gate_result = gate()
    if not isinstance(gate_result, dict) or gate_result.get('gateOpen') is not True or gate_result.get('publicCataloguesVerified') is not True:
        raise ValueError('Phase gate not passed')
    if len(repos) != 2 or repos[0].resolve() == repos[1].resolve():
        raise ValueError('Two distinct repositories required')
    spec = importlib.util.spec_from_file_location('podcast_editorial_validator', Path(__file__).resolve().parent / 'validate-podcast-editorial-review.py')
    editorial = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(editorial)
    if selection.get('language') != 'de' or selection.get('bestOf') != 8:
        raise ValueError('Selection must be German Best-of-8')
    choices = selection.get('paths')
    if not isinstance(choices, list) or not choices or len(choices) > 1000:
        raise ValueError('Explicit bounded selection required')
    if selection.get('requested') != len(choices):
        raise ValueError('Selection count mismatch')
    registries = [(repo / 'docs/podcast-rollout-de.json').read_bytes() for repo in repos]
    registry = json.loads(registries[0])
    if registry.get('language') != 'de' or registry.get('bestOf') != 8:
        raise ValueError('Invalid registry')
    rows = registry.get('paths', [])
    if not isinstance(rows, list) or any(not isinstance(p, dict) or not isinstance(p.get('id'), str) for p in rows):
        raise ValueError('Invalid registry paths')
    by_id = {p['id']: p for p in rows}
    if len(by_id) != len(rows):
        raise ValueError('Duplicate registry ID')
    seen, sources, scripts, batches = set(), set(), set(), []
    for choice in choices:
        if not isinstance(choice, dict):
            raise ValueError('Invalid review record')
        ident = choice.get('id')
        reviewer = choice.get('reviewerId')
        if (not isinstance(ident, str) or ident in seen or ident not in by_id or
                choice.get('reviewed') is not True or not isinstance(reviewer, str) or not reviewer.strip() or len(reviewer) > 200):
            raise ValueError('Unknown/duplicate ID or missing independent editorial review')
        artifact_name = choice.get('reviewArtifact')
        if not isinstance(artifact_name, str) or not Path(artifact_name).is_absolute():
            raise ValueError('Absolute private review artifact path required')
        artifact_path = Path(artifact_name)
        resolved_artifact = artifact_path.resolve()
        if (artifact_path.is_symlink() or not artifact_path.is_file() or
                any(resolved_artifact.is_relative_to(p.resolve()) for p in (*repos, PUBLIC)) or
                artifact_path.stat().st_mode & 0o077 or artifact_path.parent.stat().st_mode & 0o077):
            raise ValueError('Review artifact must be a private file in a private directory')
        artifact_bytes = artifact_path.read_bytes()
        artifact_hash = sha(artifact_bytes)
        if choice.get('reviewArtifactSha256') != artifact_hash:
            raise ValueError('Review artifact hash mismatch')
        evidence = editorial.verify(selection, json.loads(artifact_bytes), repos)
        if evidence['id'] != ident or evidence['reviewerId'] != reviewer.strip():
            raise ValueError('Review artifact identity or reviewer differs from selection')
        seen.add(ident)
        record, registry_entry_sha = registry_entry(repos, ident)
        source = record.get('source')
        script = record.get('script') or record.get('plannedScript')
        if source in sources or script in scripts:
            raise ValueError('Duplicate lesson source or script')
        sources.add(source); scripts.add(script)
        source_bytes = [checked_path(repo, source, 'learning-paths').read_bytes() for repo in repos]
        script_bytes = [checked_path(repo, script, 'podcast-scripts').read_bytes() for repo in repos]
        if source_bytes[0] != source_bytes[1] or script_bytes[0] != script_bytes[1]:
            raise ValueError('Repositories differ for ' + ident)
        if choice.get('sourceSha256') != sha(source_bytes[0]) or choice.get('scriptSha256') != sha(script_bytes[0]):
            raise ValueError('Editorial review does not bind current source and script')
        lesson, authored = json.loads(source_bytes[0]), json.loads(script_bytes[0])
        if lesson.get('key') != ident.rsplit('/', 1)[-1]:
            raise ValueError('Registry ID does not match lesson key')
        if lesson.get('podcast'):
            raise ValueError('Lesson already has podcast')
        if authored.get('pathFile') != Path(source).name or authored.get('title') != lesson.get('title', {}).get('de'):
            raise ValueError('Script does not match lesson')
        screens, coverage = lesson.get('screens'), authored.get('coverage')
        if not isinstance(screens, list) or not screens or not isinstance(coverage, dict):
            raise ValueError('Missing screen coverage')
        covered = coverage.get('screens')
        screen_titles = [s.get('title', {}).get('de') if isinstance(s, dict) and isinstance(s.get('title'), dict) else None for s in screens]
        if (not isinstance(covered, list) or len(covered) != len(screens) or
                any(not isinstance(x, str) or not x.strip() for x in covered) or
                any(not isinstance(x, str) or not x.strip() for x in screen_titles) or covered != screen_titles or
                any(not coverage.get(k) for k in ('cloze', 'compare', 'reflect'))):
            raise ValueError('Incomplete coverage declarations')
        turns, pauses = authored.get('turns'), authored.get('thinkingAfter')
        if (not isinstance(turns, list) or not 20 <= len(turns) <= 100 or
                any(not isinstance(t, str) or not 8 <= len(t.split()) <= 45 or len(t) > 600 for t in turns) or
                not isinstance(pauses, list) or len(pauses) < 2 or len(set(pauses)) != len(pauses) or
                any(type(n) is not int or not 0 < n < len(turns) for n in pauses)):
            raise ValueError('Invalid turns or pauses')
        speech = []
        for i, text in enumerate(turns):
            speech.append({'type': 'speech', 'speaker': 'host' if i % 2 == 0 else 'guest', 'text': text,
                           'direction': 'warm, gently curious; relaxed, spontaneous, gently spoken' if i % 2 == 0 else 'thoughtful, sincere; easy, spontaneous, gently spoken', 'pause_after_ms': 400})
            if i + 1 in pauses:
                speech.append({'type': 'pause', 'duration_ms': 2000})
        episode = {'version': '1.0', 'title': authored['title'], 'language': 'de',
                   'speakers': {'host': 'reference_s1', 'guest': 'reference_s2'},
                   'options': {'best_of': 8, 'temperature': 1, 'cfg': 2.5, 'seed': 4200}, 'turns': speech}
        components = ident.split('/')
        if len(components) != 3 or any(not component for component in components):
            raise ValueError('Invalid registered lesson ID')
        mapping = [{'key': lesson['key'], 'title': authored['title'], 'pathFile': Path(source).name,
                    'subject': components[0], 'module': components[1],
                    'sourceFile': source, 'firstTurn': 0, 'endTurn': len(speech), 'script': script,
                    'sourceSha256': sha(source_bytes[0]), 'scriptSha256': sha(script_bytes[0]), 'coverage': coverage}]
        batches.append({'id': ident, 'registryEntrySha256': registry_entry_sha,
                        'reviewerId': reviewer.strip(), 'reviewArtifact': str(resolved_artifact),
                        'reviewArtifactSha256': artifact_hash, 'episode': episode, 'mapping': mapping})
    return {'phaseGate': gate_result, 'registrySha256': sha(registries[0]), 'batches': batches,
            'limitations': 'Reviewer identity is asserted, not cryptographically authenticated; coverage and content correctness require separate editorial judgment.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--selection', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True, help='New private directory outside repositories and public audio')
    args = parser.parse_args()
    target = args.output.absolute()
    resolved = target.resolve()
    if any(resolved.is_relative_to(p.resolve()) for p in (*REPOS, PUBLIC)):
        raise ValueError('Output must be outside repositories and public audio')
    if target.exists() or target.is_symlink():
        raise ValueError('Output directory already exists')
    result = prepare(read(args.selection), REPOS, live_gate)
    os.mkdir(target, 0o700)
    for i, batch in enumerate(result['batches'], 1):
        folder = target / f'batch-{i:04d}'
        folder.mkdir(mode=0o700)
        for name in ('episode', 'mapping'):
            path = folder / (name + '.json')
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, 'w') as stream:
                json.dump(batch[name], stream, ensure_ascii=False, indent=2)
        batch['batchFolder'] = str(folder)
        batch['episodeSha256'] = sha((folder / 'episode.json').read_bytes())
        del batch['episode'], batch['mapping']
    fd = os.open(target / 'preparation.json', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print(json.dumps({'prepared': len(result['batches']), 'output': str(target), 'submitted': False}))


if __name__ == '__main__':
    main()
