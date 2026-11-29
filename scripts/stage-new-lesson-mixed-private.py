"""Build private mixed-audio patch artifacts after same-process live validation.

No CLI: the locked post-MP3 verifier is the only production caller. This helper
does not itself approve audio and must never be called on stored pass flags.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile


def digest(data): return hashlib.sha256(data).hexdigest()


def bundle_manifest(audio_sha, transcript_sha):
    if any(not re.fullmatch(r'[0-9a-f]{64}', str(x)) for x in (audio_sha, transcript_sha)):
        raise ValueError('Invalid bundle hash')
    return json.dumps({'audioSha256': audio_sha, 'transcriptSha256': transcript_sha},
                      sort_keys=True, separators=(',', ':')).encode('utf-8')


def create(output, batch, binding, episode, checked, encoded, encoded_sha, evidence_sha, repos, checked_path, recheck):
    """Build deterministic artifacts from revalidated inputs, never public files."""
    output, batch, encoded = Path(output), Path(batch), Path(encoded)
    if output.exists() or output.is_symlink() or output.parent.stat().st_mode & 0o077:
        raise ValueError('New private output required')
    if len(repos) != 2 or repos[0].resolve() == repos[1].resolve(): raise ValueError('Two independent repositories required')
    mapping = json.loads((batch / 'mapping.json').read_bytes())[0]
    key, source = mapping['key'], mapping['sourceFile']
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,59}', key): raise ValueError('Unsafe lesson key')
    paths = [checked_path(repo, source, 'learning-paths') for repo in repos]
    source_bytes = [p.read_bytes() for p in paths]
    if (source_bytes[0] != source_bytes[1] or digest(source_bytes[0]) != binding['sourceSha256'] or
            any('podcast' in json.loads(x) for x in source_bytes)):
        raise ValueError('Different, changed or already published source')
    audio = encoded.read_bytes()
    if not audio or encoded.is_symlink() or digest(audio) != encoded_sha: raise ValueError('Encoded audio changed')
    clips = {x['turn']: x for x in checked['clips']}
    transcript = [mapping['title'], '', 'KI-generiertes Hörskript zum Lernpfad.', '']
    for index, turn in enumerate(episode['turns']):
        if turn == {'type':'pause', 'duration_ms':2000}: transcript.extend(['[Denkpause: 2 Sekunden]', '']); continue
        if turn.get('type') != 'speech' or turn.get('speaker') not in ('host', 'guest'): raise ValueError('Unexpected turn')
        contribution = clips[index]
        transcript.extend([('Stimme 1: ' if turn['speaker'] == 'host' else 'Stimme 2: ') + contribution['text'], ''])
    lesson = json.loads(source_bytes[0])
    if not isinstance(lesson.get('screens'), list): raise ValueError('Missing source screens')
    transcript.append('Quellen zu den Inhalten:')
    for screen in lesson['screens']:
        if not isinstance(screen, dict) or not isinstance(screen.get('blocks'), list): raise ValueError('Invalid source screen')
        for block in screen['blocks']:
            if not isinstance(block, dict): raise ValueError('Invalid source block')
            if block.get('kind') != 'sources': continue
            if not isinstance(block.get('items'), list): raise ValueError('Invalid sources block')
            for item in block['items']:
                if not isinstance(item, dict) or not isinstance(item.get('label'), dict): raise ValueError('Invalid source item')
                label, url = item['label'].get('de'), item.get('url')
                if (not isinstance(label, str) or not label.strip() or not isinstance(url, str) or not url.strip() or
                        any(c in label or c in url for c in '\r\n')): raise ValueError('Invalid source label or URL')
                transcript.append(label + ': ' + url)
    transcript_bytes = '\n'.join(transcript).encode()
    manifest = bundle_manifest(encoded_sha, digest(transcript_bytes))
    bundle = 'bundle-' + digest(manifest)
    duration = evidence_sha['duration']
    if not isinstance(duration, (float, int)) or duration <= 0: raise ValueError('Invalid measured duration')
    metadata = {'src':'/learning-audio/'+bundle+'/audio.mp3', 'language':'de', 'filename':key+'.mp3',
                'transcript':'/learning-audio/'+bundle+'/transcript.txt', 'durationSeconds':duration}
    before = '  "screens": ['
    after = '  "podcast": ' + json.dumps(metadata, ensure_ascii=False, indent=2).replace('\n', '\n  ') + ',\n' + before
    patch = ['*** Begin Patch']
    for path, data in zip(paths, source_bytes):
        if data.decode('utf-8').count(before) != 1: raise ValueError('Unexpected lesson formatting')
        patch.extend(['*** Update File: '+str(path), '@@', '-'+before, *['+'+x for x in after.splitlines()]])
    patch.append('*** End Patch')
    artifacts = {'audio.mp3':audio, 'transcript.txt':transcript_bytes, 'manifest.json':manifest, 'metadata.patch':('\n'.join(patch)+'\n').encode()}
    if recheck() != checked or [p.read_bytes() for p in paths] != source_bytes or digest(encoded.read_bytes()) != encoded_sha:
        raise ValueError('Evidence changed during staging')
    record = {'schema':'new-lesson-mixed-private-candidate-v1', 'lessonId':binding['lessonId'], 'sourceSha256':binding['sourceSha256'],
              'scriptSha256':binding['scriptSha256'], 'reviewArtifactSha256':binding['reviewArtifactSha256'],
              'mp3Sha256':encoded_sha, 'bundleName':bundle, 'postEncodeProofSha256':evidence_sha['proofSha256'], 'metadata':metadata,
              'artifacts':{name:digest(data) for name,data in artifacts.items()}, 'publicFilesWritten':False,
              'metadataApplied':False, 'releaseApproved':False, 'humanListeningReview':False,
              'limitations':'Private proposal only; audio provenance, model origin and reviewer identity are not authenticated; no human listening.'}
    with tempfile.TemporaryDirectory(prefix='.mixed-candidate-', dir=output.parent) as temp:
        folder = Path(temp)
        for name, data in {**artifacts, 'candidate.json':json.dumps(record, ensure_ascii=False, indent=2).encode()}.items():
            fd = os.open(folder / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'wb') as f: f.write(data)
        if recheck() != checked or [p.read_bytes() for p in paths] != source_bytes or digest(encoded.read_bytes()) != encoded_sha:
            raise ValueError('Evidence changed while writing candidate')
        os.rename(folder, output)
    return record
