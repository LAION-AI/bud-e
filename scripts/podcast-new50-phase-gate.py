"""Read-only, fail-closed gate before commissioning the remaining German scripts."""
import hashlib
import json
from pathlib import Path
import sys
import urllib.request

REPOS = (Path('/mnt/md3/spirit/bud-e-frontend'), Path('/mnt/md3/spirit/school-bud-e-frontend+'))
ORIGINS = ('https://bud-e.ai', 'https://school.bud-e.ai')
PUBLIC = Path('/var/lib/bude-learning-audio')


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def records(catalogue):
    if catalogue.get('errors') or catalogue.get('warnings'):
        raise ValueError('Live catalogue has errors or warnings')
    result = {}
    for subject in catalogue['subjects']:
        for module in subject['modules']:
            for row in module['paths']:
                key = f"{subject['key']}/{module['key']}/{row['key']}"
                if key in result:
                    raise ValueError('Duplicate live learning path')
                result[key] = row.get('podcast')
    return result


def local_gate(repos, manifest):
    if manifest.get('language') != 'de' or manifest.get('requested') != 50 or len(manifest.get('paths', [])) != 50:
        raise ValueError('Expected the exact approved German 50-path manifest')
    ids = [row['id'] for row in manifest['paths']]
    if len(set(ids)) != 50:
        raise ValueError('Duplicate path in approved manifest')
    missing, ready = [], {}
    for row in manifest['paths']:
        values = []
        for repo in repos:
            path = (repo / row['source']).resolve()
            if not path.is_relative_to((repo / 'learning-paths').resolve()):
                raise ValueError('Unsafe source path')
            lesson = json.loads(path.read_text())
            podcast = lesson.get('podcast')
            values.append(podcast if isinstance(podcast, dict) and podcast.get('language') == 'de' else None)
        if None in values or values[0] != values[1]:
            missing.append(row['id'])
        else:
            ready[row['id']] = values[0]
    return ready, missing


def live_gate(ready, catalogues):
    for catalogue in catalogues:
        live = records(catalogue)
        for key, value in ready.items():
            if live.get(key) != value:
                raise ValueError('Public catalogue does not match local podcast: ' + key)


def main():
    manifests = [repo / 'docs/podcast-new50-de-20261113.json' for repo in REPOS]
    if digest(manifests[0]) != digest(manifests[1]):
        raise ValueError('Approved manifests differ between repositories')
    manifest = json.loads(manifests[0].read_text())
    ready, missing = local_gate(REPOS, manifest)
    result = {'approved50': 50, 'presentBothRepositories': len(ready), 'missing': missing,
              'publicCataloguesVerified': False, 'gateOpen': False}
    if not missing:
        for row in manifest['paths']:
            podcast = ready[row['id']]
            for field in ('src', 'transcript'):
                value = podcast.get(field, '')
                if not value.startswith('/learning-audio/') or '/' in value[len('/learning-audio/'):]:
                    raise ValueError('Unsafe public asset path')
                path = (PUBLIC / value[len('/learning-audio/'):]).resolve()
                if not path.is_relative_to(PUBLIC.resolve()) or not path.is_file():
                    raise ValueError('Public asset absent: ' + row['id'])
                if field == 'src':
                    with path.open('rb') as stream:
                        prefix = stream.read(64)
                    for origin in ORIGINS:
                        request = urllib.request.Request(origin + value, headers={'Range': 'bytes=0-63'})
                        with urllib.request.urlopen(request, timeout=30) as response:
                            if response.status != 206 or response.read() != prefix:
                                raise ValueError('Public audio range differs: ' + row['id'])
        catalogues = []
        for origin in ORIGINS:
            with urllib.request.urlopen(origin + '/api/learning-paths?reload=1', timeout=30) as response:
                catalogues.append(json.load(response))
        live_gate(ready, catalogues)
        result.update(publicCataloguesVerified=True, gateOpen=True)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['gateOpen'] else 1


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({'gateOpen': False, 'error': str(error)}, ensure_ascii=False))
        sys.exit(2)
