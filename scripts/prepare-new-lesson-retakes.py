"""Prepare source-bound failed new-lesson turns; never submit or adopt.

Explicit selection JSON: {"turns":[{"turn":0}, {"turn":2,
"revisionArtifact":"/private/review.json","revisionSha256":"..."}]}.
Revision artifacts are asserted independent editorial reviews, not identity or
semantic proof. New-lesson retakes are NOT compatible with the legacy inventory
review/adoption path and must remain quarantined until independently reviewed.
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
def load(name, path):
    spec = importlib.util.spec_from_file_location(name, HERE / path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module

binding_builder = load('retake_binding', 'create-new-lesson-binding.py')
review = load('retake_lesson_review', 'review-new-lesson-fleet.py')
legacy = load('retake_chunks', 'prepare-podcast-fleet-retakes.py')
PRIVATE = review.fleet.PRIVATE
CHECKS = ('meaning', 'exerciseCoverage', 'numbers', 'negation', 'safety')


def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path): return json.loads(Path(path).read_bytes())


def revision(choice, original, lesson_id, turn, binding_sha):
    path, expected = choice.get('revisionArtifact'), choice.get('revisionSha256')
    if path is None and expected is None: return original, None
    if not isinstance(path, str) or not Path(path).is_absolute() or not re.fullmatch(r'[0-9a-f]{64}', str(expected)):
        raise ValueError('Revision requires private pinned review artifact')
    path = Path(path)
    if (path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(PRIVATE.resolve()) or
            path.stat().st_mode & 0o077 or path.parent.stat().st_mode & 0o077 or digest(path) != expected):
        raise ValueError('Revision review artifact unsafe or changed')
    data = read(path)
    author, reviewer = data.get('authorId'), data.get('reviewerId')
    if (data.get('schema') != 'new-lesson-retake-revision-v1' or data.get('approved') is not True or
            data.get('independentReview') is not True or data.get('lessonId') != lesson_id or
            type(data.get('turn')) is not int or data['turn'] != turn or data.get('bindingSha256') != binding_sha or
            data.get('beforeText') != original or not isinstance(data.get('afterText'), str) or not data['afterText'].strip() or
            data['afterText'] == original or not isinstance(data.get('reason'), str) or not data['reason'].strip() or
            not isinstance(author, str) or not author.strip() or not isinstance(reviewer, str) or not reviewer.strip() or
            author.strip().casefold() == reviewer.strip().casefold() or not isinstance(data.get('checks'), dict) or
            any(data['checks'].get(key) is not True for key in CHECKS)):
        raise ValueError('Revision lacks independent source-bound editorial declaration')
    return data['afterText'], {'artifactPath': str(path.resolve()), 'artifactSha256': expected,
                              'authorId': author.strip(), 'reviewerId': reviewer.strip(), 'reason': data['reason'],
                              'beforeText': original, 'afterText': data['afterText'],
                              'limitations': 'Identity and independent editorial judgment are asserted, not authenticated.'}


def build(batch, binding_path, segment_path, selection_path, fleet_work, task_id, pins_path, source_selection, repos=review.REPOS):
    """Validate and prepare data in memory; no order, job or output writes."""
    batch, binding_path, segment_path, selection_path, fleet_work, pins_path, source_selection = map(
        Path, (batch, binding_path, segment_path, selection_path, fleet_work, pins_path, source_selection))
    binding = read(binding_path); binding_sha = digest(binding_path)
    if binding.get('schema') != 'new-lesson-binding-v1' or binding.get('releaseApproved') is not False:
        raise ValueError('Invalid source lesson binding')
    pins_sha, source_selection_sha = digest(pins_path), digest(source_selection)
    segment_sha, selection_sha = digest(segment_path), digest(selection_path)
    pins = read(pins_path)
    rebuilt = binding_builder.build(fleet_work, task_id, batch.parent / 'preparation.json', source_selection, pins, repos)
    if rebuilt != binding or binding.get('taskId') != task_id:
        raise ValueError('Fleet binding does not reconstruct')
    episode, timeline = review.validate(batch, binding, repos)
    inputs = {n: digest(p) for n, p in review.input_paths(batch, binding).items()}
    result = read(segment_path)
    timeline = review.timeline_for_result(batch, episode, result, timeline)
    if (result.get('schema') != 'new-lesson-segment-review-v1' or result.get('passed') is not False or
            result.get('segmentAsrPassed') is not False or result.get('binding') != binding or
            result.get('bindingSha256') != binding_sha or result.get('inputs') != inputs):
        raise ValueError('Segment result is not a bound failed lesson review')
    rows = result.get('turns')
    if not isinstance(rows, list) or len(rows) != len(timeline): raise ValueError('Incomplete segment review')
    by_turn = {}
    for row, t in zip(rows, timeline):
        if not isinstance(row, dict) or row.get('turn') != t['turn'] or row.get('text') != t['text'] or t['turn'] in by_turn:
            raise ValueError('Segment text or order differs from source script')
        by_turn[t['turn']] = (row, t)
    selection = read(selection_path)
    choices = selection.get('turns') if isinstance(selection, dict) else None
    if not isinstance(choices, list) or not 1 <= len(choices) <= 100 or any(not isinstance(x, dict) for x in choices):
        raise ValueError('Finite explicit failed-turn selection required')
    ids = [x.get('turn') for x in choices]
    if any(type(n) is not int or n not in by_turn for n in ids) or len(set(ids)) != len(ids):
        raise ValueError('Invalid or duplicate speech turn')
    output_turns, mapping, clip_pins = [], [], []
    with tempfile.TemporaryDirectory(prefix='lesson-retake-check-') as temp:
        for choice in choices:
            turn = choice['turn']; row, item = by_turn[turn]
            if row.get('passed') is not False or (review.exact(item['text'], row.get('whisperWords', [])) and
                                                  review.exact(item['text'], row.get('parakeetWords', []))):
                raise ValueError('Selected turn is not an actual ASR failure')
            clip = segment_path.parent / ('turn-%04d.wav' % turn)
            if clip.is_symlink() or not clip.is_file() or digest(clip) != row.get('clipSha256'):
                raise ValueError('Source clip hash changed')
            extracted = Path(temp) / 'clip.wav'
            review.fleet.command(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1', '-ss', str(item['start_s']),
                '-t', str(item['end_s'] - item['start_s']), '-i', str(batch / 'original.mp3'), '-ar', '16000',
                '-ac', '1', '-c:a', 'pcm_s16le', '-y', str(extracted)])
            if digest(extracted) != row['clipSha256']:
                raise ValueError('Clip is not the pinned report interval of the source audio')
            original = episode['turns'][turn]
            if original.get('type') != 'speech' or original.get('text') != item['text']:
                raise ValueError('Selected turn differs from source speech')
            text, revision_proof = revision(choice, item['text'], binding['lessonId'], turn, binding_sha)
            first = len(output_turns)
            for chunk in legacy.chunks(text):
                output_turns.append({**original, 'text': chunk, 'pause_after_ms': 400})
            mapping.append({'kind': 'retake', 'reviewKind': 'lesson-turn-retake', 'firstTurn': first, 'endTurn': len(output_turns),
                            'sourceLessonId': binding['lessonId'], 'sourceTurn': turn, 'beforeText': item['text'],
                            'replacementText': text, 'sourceClipSha256': row['clipSha256'],
                            'sourceBindingSha256': binding_sha, 'segmentReviewSha256': segment_sha,
                            'editorialRevision': revision_proof})
            clip_pins.append({'turn': turn, 'sha256': row['clipSha256']})
    seed = int(hashlib.sha256((binding_sha + ',' + ','.join(map(str, ids))).encode()).hexdigest()[:7], 16)
    retake_episode = {'version': '1.0', 'title': 'Gezielte neue Lernpodcast-Neuaufnahmen', 'language': 'de',
                      'speakers': episode['speakers'], 'options': {'best_of': 8, 'temperature': 1, 'cfg': 2.5, 'seed': seed},
                      'turns': output_turns}
    provenance = {'schema': 'new-lesson-retake-preparation-v1', 'reviewKind': 'lesson-turn-retake', 'lessonId': binding['lessonId'], 'sourceTaskId': task_id,
                  'sourceBindingSha256': binding_sha, 'segmentReviewSha256': segment_sha,
                  'selectionSha256': selection_sha, 'pinsSha256': pins_sha, 'sourceSelectionSha256': source_selection_sha,
                  'sourceInputs': inputs, 'sourceClips': clip_pins,
                  'reviewRequired': True, 'adoptionAllowed': False,
                  'limitations': 'Retakes are unreviewed; separate new-lesson review and adoption are not implemented. Editorial identities are not authenticated.'}
    if (binding_builder.build(fleet_work, task_id, batch.parent / 'preparation.json', source_selection, read(pins_path), repos) != binding or
            digest(binding_path) != binding_sha or digest(segment_path) != provenance['segmentReviewSha256'] or
            digest(pins_path) != pins_sha or digest(source_selection) != source_selection_sha or
            digest(selection_path) != provenance['selectionSha256'] or
            {n: digest(p) for n, p in review.input_paths(batch, binding).items()} != inputs or
            any(digest(segment_path.parent / ('turn-%04d.wav' % x['turn'])) != x['sha256'] for x in clip_pins)):
        raise ValueError('Source evidence changed during preparation')
    for row in mapping:
        rev = row['editorialRevision']
        if rev and digest(rev['artifactPath']) != rev['artifactSha256']: raise ValueError('Revision changed')
    return retake_episode, mapping, provenance


def write_new(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream: json.dump(data, stream, ensure_ascii=False, indent=2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('batch', 'binding', 'segment-review', 'selection', 'fleet-work', 'pins', 'source-selection', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--task-id', required=True)
    for name in ('binding', 'segment-review', 'selection'):
        parser.add_argument('--' + name + '-sha256', required=True)
    args = parser.parse_args()
    for p in (args.batch, args.binding, args.segment_review, args.selection, args.fleet_work, args.pins, args.source_selection):
        if not p.is_absolute() or p.is_symlink() or not p.exists() or not p.resolve().is_relative_to(PRIVATE.resolve()):
            raise ValueError('Inputs must be existing private production paths')
    for p in (args.binding, args.segment_review, args.selection, args.pins, args.source_selection):
        if not p.is_file() or p.stat().st_mode & 0o077 or p.parent.stat().st_mode & 0o077:
            raise ValueError('Input evidence must be private')
    output = args.output
    if (not output.is_absolute() or not output.resolve().is_relative_to(PRIVATE.resolve()) or output.exists() or output.is_symlink() or
            not output.parent.is_dir() or output.parent.stat().st_mode & 0o077 or
            output.resolve().is_relative_to(args.fleet_work.resolve()) or output.resolve().is_relative_to(args.batch.resolve())):
        raise ValueError('Output must be a new private directory outside fleet work and source batch')
    for path, expected in ((args.binding, args.binding_sha256), (args.segment_review, args.segment_review_sha256), (args.selection, args.selection_sha256)):
        if not re.fullmatch(r'[0-9a-f]{64}', expected) or digest(path) != expected: raise ValueError('Input evidence SHA mismatch')
    with open(PRIVATE / '.fleet-retake-review.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for path, expected in ((args.binding, args.binding_sha256), (args.segment_review, args.segment_review_sha256), (args.selection, args.selection_sha256)):
            if digest(path) != expected: raise ValueError('Input evidence changed before preparation')
        episode, mapping, proof = build(args.batch, args.binding, args.segment_review, args.selection, args.fleet_work,
                                        args.task_id, args.pins, args.source_selection)
        os.mkdir(output, 0o700)
        write_new(output / 'episode.json', episode); write_new(output / 'mapping.json', mapping)
        proof['episodeSha256'] = digest(output / 'episode.json'); proof['mappingSha256'] = digest(output / 'mapping.json')
        episode2, mapping2, proof2 = build(args.batch, args.binding, args.segment_review, args.selection, args.fleet_work,
                                           args.task_id, args.pins, args.source_selection)
        if (episode2 != episode or mapping2 != mapping or
                any(proof.get(k) != v for k, v in proof2.items())):
            raise ValueError('Evidence changed while writing retake; incomplete directory must not be used')
        write_new(output / 'provenance.json', proof)
    print(json.dumps({'batchFolder': str(output), 'episodeSha256': proof['episodeSha256'], 'turns': len(mapping),
                      'reviewKind': 'lesson-turn-retake',
                      'submitted': False, 'adoptionAllowed': False}))


if __name__ == '__main__': main()
