"""Explicitly selected, source-bound new German episodes. Never edits lessons.

Requires clear clip checks, correct rendered hash/identity, correct script order,
and a complete encoded-episode pause check. Stages immutable public versions and
an apply_patch proposal for BOTH sites; no global ASR waiver or claimed listening.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil

for variable in ['OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS']:
    os.environ[variable] = '2'
import numpy as np

HERE = Path(__file__).resolve().parent
REPOS = [Path('/mnt/md3/spirit/bud-e-frontend'), Path('/mnt/md3/spirit/school-bud-e-frontend+')]
PUBLIC = Path('/var/lib/bude-learning-audio')


def load_cli():
    spec = importlib.util.spec_from_file_location('checked_stage_cleanup', HERE / 'cleanup-learning-podcasts.py')
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    return cli


def pause_audit(cli, lesson, timeline, audio):
    samples = np.frombuffer(cli.ffmpeg(['-i', str(audio), '-ar', '16000', '-ac', '1', '-f', 'f32le', '-']), dtype='<f4')
    intervals = [q for q in cli.quiet_intervals(samples) if q[1] - q[0] > 1.001]
    unexpected = []
    for a, b in intervals:
        intended = any(any(t['type'] == 'pause' for t in lesson['episode']['turns'][p['turn'] + 1:n['turn']])
                       and a < n['start'] and b > p['end']
                       and b - a <= p['gapAfter'] + 1 for p, n in zip(timeline, timeline[1:]))
        if not intended:
            unexpected.append([a, b])
    if unexpected:
        raise ValueError('Unplanned encoded pause above 1 second: ' + str(unexpected))
    return {'decodedDurationSeconds': len(samples) / 16000, 'longQuiet': intervals,
            'unexpectedLongQuiet': [], 'thresholdDb': -42}


def plan_matches(cli, entry, plan):
    if plan.get('text') != entry['text'] or plan.get('audioSha256') != cli.digest(Path(entry['audio'])):
        return False
    adopted = entry.get('adoptedRetake')
    if adopted and not any(edit.get('kind') == 'independently-verified-exact-script-retake' and
                           edit.get('source') == adopted['sha256'] for edit in plan['edits']):
        return False
    return True


CONTENT_REQUIRED_REVISIONS = {
    'kisten-mit-namen-py': (453,),
    'vererbung-und-polymorphie': (870,),
    'der-mann-in-der-mitte': (963,),
    'wie-gpt-denkt': (1134, 1135),
    'algorithmen-die-nichts-lernen': (1094,),
    'wer-entscheidet': (784, 793),
    'datenkapselung': (882,),
    'ueber-menschen-wenig': (683,),
    'verboten-ausser-erlaubt': (653,),
}


def missing_content_revisions(key, entries):
    by_index = {entry['index']: entry for entry in entries}
    return [i for i in CONTENT_REQUIRED_REVISIONS.get(key, ())
            if i not in by_index or not (by_index[i].get('adoptedRetake') or {}).get('editorialRevision')]


def stage(work, keys):
    cli = load_cli()
    data = cli.read(work / 'inventory.json')
    order = cli.read(REPOS[0] / 'docs/podcast-new50-de-20261113.json')
    targets = {p['source']: p for p in order['paths']}
    found, releases, errors, patches = set(), [], [], ['*** Begin Patch']
    output = work / 'new-releases'
    for lesson in data['lessons']:
        if lesson['key'] not in keys:
            continue
        found.add(lesson['key'])
        try:
            target = targets[lesson['sourceFile']]
            authored_path = REPOS[0] / target['script']
            authored = cli.read(authored_path)
            if cli.digest(authored_path) != target['scriptSha256']:
                raise ValueError('Authored script changed after coverage review')
            entries = [data['entries'][i] for i in lesson['entries']]
            if missing_content_revisions(lesson['key'], entries):
                raise ValueError('Required content-coverage revision has not been adopted')
            plans = [cli.read(work / 'plans' / f'{e["index"]:05}.json') for e in entries]
            if len(entries) != len(authored['turns']):
                raise ValueError('Rendered speech does not cover the authored script')
            for entry, original in zip(entries, authored['turns']):
                revision = (entry.get('adoptedRetake') or {}).get('editorialRevision')
                if revision:
                    if (revision.get('approved') is not True or revision.get('originalIdentity') != entry['identity'] or
                            revision.get('beforeText') != original or revision.get('afterText') != entry['text'] or
                            not revision.get('reason')):
                        raise ValueError('Revision does not match immutable authored script')
                elif entry['text'] != original:
                    raise ValueError('Unmarked difference from authored script')
            if any(p['algorithm'] != cli.ALGORITHM or not plan_matches(cli, e, p) or cli.unresolved(work, e, p) for e, p in zip(entries, plans)):
                raise ValueError('Open clip-level review flags')
            for entry in entries:
                cli.verify_source(entry)
            changed = any(p['edits'] for p in plans)
            rendered = work / 'episodes' / lesson['id'] / 'result.json'
            if changed or rendered.exists():
                folder = work / 'episodes' / lesson['id']
                result = cli.read(folder / 'result.json')
                audio = folder / 'cleaned.mp3'
                proofs = [cli.verification(work, e, p) for e, p in zip(entries, plans)]
                identity = hashlib.sha256(json.dumps({'lesson': lesson, 'plans': plans, 'proofs': proofs,
                                                      'renderVersion': cli.RENDER_VERSION}, sort_keys=True).encode()).hexdigest()
                if result.get('identity') != identity or result['needsReview'] or result.get('renderVersion') != cli.RENDER_VERSION:
                    raise ValueError('Rendered file differs from current reviewed plans')
            else:
                folder = Path(lesson['folder']) / lesson['key']
                result = cli.read(folder / 'result.json')
                audio = folder / 'reviewed.mp3'
                reviews = cli.read(folder / 'review.json')
                if any(r['needsReview'] for r in reviews) or [r['text'] for r in reviews] != authored['turns'] or not result.get('finalAudit') or result['finalAudit']['contextReview']:
                    raise ValueError('Unchanged episode lacks a clear final review')
            sha = cli.digest(audio)
            if sha != result['sha256']:
                raise ValueError('Episode MP3 checksum mismatch')
            pause_check = pause_audit(cli, lesson, result['timeline'], audio)
            duration = result['durationSeconds']
            if abs(duration - pause_check['decodedDurationSeconds']) > .1:
                raise ValueError('Encoded duration mismatch')
            source_id = hashlib.sha256(lesson['sourceFile'].encode()).hexdigest()[:8]
            basename = 'lernweg-' + source_id + '-' + lesson['key'][:60].rstrip('-') + '-de-q' + sha[:10]
            if not re.fullmatch('[a-z0-9][a-z0-9-]{0,99}', basename):
                raise ValueError('Unsafe public filename')
            metadata = {'src': '/learning-audio/' + basename + '.mp3', 'language': 'de',
                        'filename': lesson['key'] + '.mp3', 'transcript': '/learning-audio/' + basename + '.txt',
                        'durationSeconds': duration}
            edits = []
            for repo in REPOS:
                source = repo / lesson['sourceFile']
                value = cli.read(source)
                if cli.content_digest(value) != lesson['sourceContentSha256']:
                    raise ValueError('Lesson content changed since script was authored')
                if value.get('podcast') == metadata:
                    continue
                if value.get('podcast'):
                    raise ValueError('A different podcast is already published')
                before = '  "screens": ['
                if source.read_text().count(before) != 1:
                    raise ValueError('Unexpected source formatting')
                after = '  "podcast": ' + json.dumps(metadata, ensure_ascii=False, indent=2).replace('\n', '\n  ') + ',\n' + before
                cli.save(output / 'backups' / repo.name / lesson['sourceFile'], value)
                edits.extend(['*** Update File: ' + str(source), '@@', '-' + before,
                              *['+' + line for line in after.splitlines()]])
            lines = [lesson['mapping']['title'], '', 'KI-generiertes Hörskript zum Lernpfad.', '']
            by_turn = {e['turn']: e['text'] for e in entries}
            for number in range(lesson['mapping']['firstTurn'], lesson['mapping']['endTurn']):
                turn = lesson['episode']['turns'][number]
                lines.extend([(('Stimme 1: ' if turn['speaker'] == 'host' else 'Stimme 2: ') + turn['text'])
                              if turn['type'] == 'speech' else '[Denkpause: 2 Sekunden]', ''])
                if turn['type'] == 'speech':
                    lines[-2] = ('Stimme 1: ' if turn['speaker'] == 'host' else 'Stimme 2: ') + by_turn[number]
            text = '\n'.join(lines)
            public_audio, transcript = PUBLIC / (basename + '.mp3'), PUBLIC / (basename + '.txt')
            if public_audio.exists() and cli.digest(public_audio) != sha:
                raise ValueError('Never overwrite a different public audio')
            if transcript.exists() and transcript.read_text() != text:
                raise ValueError('Never overwrite a different transcript')
            temporary = public_audio.with_suffix('.mp3.pending')
            shutil.copyfile(audio, temporary); temporary.chmod(0o644); temporary.replace(public_audio)
            temporary = transcript.with_suffix('.txt.pending')
            temporary.write_text(text); temporary.chmod(0o644); temporary.replace(transcript)
            patches.extend(edits)
            release = {'source': lesson['sourceFile'], 'key': lesson['key'], 'podcast': metadata, 'sha256': sha,
                       'originalPrivateAudio': str(audio), 'pauseAudit': pause_check,
                       'humanListeningReview': False, 'automaticPublication': False}
            cli.save(output / (lesson['key'] + '.json'), release)
            releases.append(release)
        except (ValueError, KeyError, OSError) as error:
            errors.append({'key': lesson['key'], 'error': str(error)})
    if found != keys:
        raise ValueError('Some explicitly selected keys are missing')
    patches.append('*** End Patch')
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    patch = output / 'metadata.patch'
    patch.write_text('\n'.join(patches) + '\n'); patch.chmod(0o600)
    cli.save(output / 'release.json', {'episodes': releases, 'errors': errors, 'metadataApplied': False})
    print(json.dumps({'staged': len(releases), 'errors': errors, 'patch': str(patch)}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, default=Path('/mnt/md3/spirit/bude-podcast-production/audio-cleanup-20261115'))
    parser.add_argument('--keys', required=True)
    args = parser.parse_args()
    stage(args.work, set(args.keys.split(',')))
