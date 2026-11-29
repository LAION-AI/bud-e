"""Offline, fail-closed review of a new lesson fleet job; never publish.

The separately supplied binding JSON must contain episodeSha256, mappingSha256,
materializedSha256, and preparationSha256. Set materializedPath to the absolute
fleet task-ledger manifest path (otherwise the batch directory is used). This is an integrity
binding, not an authenticated approval. All models must already be local.
"""
import argparse
import fcntl
import importlib.util
import json
import math
import os
from pathlib import Path
import tempfile
import podcast_lesson_cache as cache
import lesson_audio_timeline as audio_timeline

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('fleet_review', HERE / 'review-fleet-podcasts.py')
fleet = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fleet)
REPOS = (Path('/mnt/md3/spirit/bud-e-frontend'), Path('/mnt/md3/spirit/school-bud-e-frontend+'))


def input_paths(batch, binding):
    batch = Path(batch)
    materialized = Path(binding.get('materializedPath', batch / 'materialized.json'))
    if not materialized.is_absolute():
        raise ValueError('Materialized manifest path must be absolute')
    return {n: materialized if n == 'materialized.json' else batch / n for n in
            ('episode.json', 'mapping.json', 'materialized.json', 'report.json', 'original.mp3')}


def validate(batch, binding, repos=REPOS):
    paths = input_paths(batch, binding)
    for name, key in [('episode.json', 'episodeSha256'), ('mapping.json', 'mappingSha256'),
                      ('materialized.json', 'materializedSha256')]:
        if fleet.digest(paths[name]) != binding.get(key):
            raise ValueError('Missing or mismatched ' + key)
    preparation_path = batch.parent / 'preparation.json'
    if fleet.digest(preparation_path) != binding.get('preparationSha256'):
        raise ValueError('Preparation hash mismatch')
    preparation = fleet.read(preparation_path)
    prepared = [b for b in preparation.get('batches', []) if b.get('batchFolder') == str(batch)]
    if len(prepared) != 1 or prepared[0].get('episodeSha256') != binding['episodeSha256']:
        raise ValueError('Episode not bound to preparation')
    episode, mapping, report, manifest = (fleet.read(paths[n]) for n in
        ('episode.json', 'mapping.json', 'report.json', 'materialized.json'))
    fleet.check_source_hashes(batch / 'original.mp3', batch / 'report.json', manifest)
    if episode.get('language') != 'de' or episode.get('options', {}).get('best_of') != 8:
        raise ValueError('Only German Best-of-8')
    if report.get('job', {}).get('state') != 'completed' or not fleet.review.report_script_matches(report.get('script'), episode):
        raise ValueError('Report does not contain the completed exact script')
    if not isinstance(mapping, list) or len(mapping) != 1 or not isinstance(mapping[0], dict):
        raise ValueError('Exactly one lesson mapping required')
    m = mapping[0]
    if len(repos) != 2 or repos[0].resolve() == repos[1].resolve():
        raise ValueError('Two distinct source repositories required')
    content = []
    for key, prefix, hashkey in [('sourceFile', 'learning-paths', 'sourceSha256'), ('script', 'podcast-scripts', 'scriptSha256')]:
        value = m.get(key)
        if not isinstance(value, str) or not value.startswith(prefix + '/'):
            raise ValueError('Unsafe source path')
        paths = [(repo / value).resolve() for repo in repos]
        if any(not p.is_relative_to((repo / prefix).resolve()) or not p.is_file() for p, repo in zip(paths, repos)):
            raise ValueError('Missing or unsafe source')
        data = [p.read_bytes() for p in paths]
        if data[0] != data[1] or fleet.hashlib.sha256(data[0]).hexdigest() != m.get(hashkey):
            raise ValueError('Source hash or repository mismatch')
        content.append(json.loads(data[0]))
    lesson, script = content
    if (m.get('key') != lesson.get('key') or m.get('title') != script.get('title') or
        script.get('title') != lesson.get('title', {}).get('de') or m.get('pathFile') != Path(m['sourceFile']).name or
        script.get('pathFile') != m['pathFile'] or m.get('coverage') != script.get('coverage')):
        raise ValueError('Lesson/script identity mismatch')
    turns = episode.get('turns')
    authored = script.get('turns')
    if not isinstance(turns, list) or not isinstance(authored, list) or not authored or len(turns) > 200:
        raise ValueError('Invalid turns')
    speech = [i for i, t in enumerate(turns) if isinstance(t, dict) and t.get('type') == 'speech']
    if ([turns[i].get('text') for i in speech] != authored or m.get('firstTurn') != 0 or
        m.get('endTurn') != len(turns) or any(t.get('type') not in ('speech', 'pause') for t in turns)):
        raise ValueError('Mapping or authored speech mismatch')
    expected = []
    for i, text in enumerate(authored):
        expected.append({'type': 'speech', 'speaker': 'host' if i % 2 == 0 else 'guest', 'text': text,
                         'direction': 'warm, gently curious; relaxed, spontaneous, gently spoken' if i % 2 == 0 else 'thoughtful, sincere; easy, spontaneous, gently spoken', 'pause_after_ms': 400})
        if i + 1 in script.get('thinkingAfter', []):
            expected.append({'type': 'pause', 'duration_ms': 2000})
    if turns != expected or episode.get('title') != script.get('title'):
        raise ValueError('Episode differs from authored turns and pauses')
    timeline = report.get('timeline')
    if not isinstance(timeline, list) or [t.get('turn') for t in timeline] != speech:
        raise ValueError('Incomplete or reordered timeline')
    end = 0
    for t in timeline:
        a, b = t.get('start_s'), t.get('end_s')
        if (t.get('text') != turns[t['turn']]['text'] or any(type(x) not in (int, float) or not math.isfinite(x) for x in (a, b))
                or a < end or a < 0 or a >= b):
            raise ValueError('Invalid timeline')
        end = b
    return episode, timeline


def exact(text, words):
    check = fleet.cleanup.transcript_check(text, words)
    return bool(check['anchor'] and check['joinedEqual'] and not check['match'].get('protectedDifference')
                and check['anchor']['index'] == len(words) - 1)


def timeline_for_result(batch, episode, result, raw_timeline=None):
    if result.get('timelineResolution') is None:
        return raw_timeline if raw_timeline is not None else fleet.read(Path(batch) / 'report.json')['timeline']
    report = fleet.read(Path(batch) / 'report.json')
    return audio_timeline.from_result(episode, report, result, fleet.samples(Path(batch) / 'original.mp3'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('batch', type=Path)
    parser.add_argument('--binding', type=Path, required=True)
    parser.add_argument('--whisper-model', type=Path, required=True)
    parser.add_argument('--parakeet-model', type=Path, required=True)
    parser.add_argument('--resume', action='store_true', help='Resume immutable input/model/helper-bound per-turn evidence')
    args = parser.parse_args()
    for path in (args.batch, args.binding, args.parakeet_model):
        if not path.exists() or not path.resolve().is_relative_to(fleet.PRIVATE):
            parser.error('Inputs must exist in private production storage')
    if args.whisper_model.resolve() != fleet.WHISPER_SMALL or not (args.whisper_model / 'model.bin').is_file():
        parser.error('Pinned local Whisper snapshot required')
    if not (args.parakeet_model / 'encoder-model.int8.onnx').is_file():
        parser.error('Local Parakeet required; downloads forbidden')
    os.umask(0o077)
    with open(fleet.PRIVATE / '.fleet-retake-review.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        binding = fleet.read(args.binding)
        manifest_path = input_paths(args.batch, binding)['materialized.json']
        if not manifest_path.is_file() or not manifest_path.resolve().is_relative_to(fleet.PRIVATE):
            parser.error('Materialized manifest must exist in private production storage')
        episode, timeline = validate(args.batch, binding)
        timeline, timeline_resolution = audio_timeline.resolve(episode, fleet.read(args.batch / 'report.json'),
                                                              len(fleet.samples(args.batch / 'original.mp3')))
        initial = {n: fleet.digest(p) for n, p in input_paths(args.batch, binding).items()}
        key, identity = cache.fingerprint([args.binding, *input_paths(args.batch, binding).values()],
                                          (args.whisper_model, args.parakeet_model))
        os.environ['HF_HUB_OFFLINE'] = '1'
        os.environ['TRANSFORMERS_OFFLINE'] = '1'
        from faster_whisper import WhisperModel
        whisper = para = None
        parent = args.batch / 'private-lesson-reviews'
        parent.mkdir(mode=0o700, exist_ok=True)
        out = cache.directory(parent, key, identity, args.resume)
        rows = []
        for t in timeline:
            cached = cache.turn(out, t['turn'], key)
            if cached is not None:
                if cached.get('text') != t['text'] or cached.get('turn') != t['turn']:
                    raise ValueError('Cached turn identity differs')
                rows.append(cached)
                continue
            if whisper is None:
                whisper = WhisperModel(str(args.whisper_model), device='cpu', compute_type='int8', cpu_threads=2, local_files_only=True)
                para = fleet.asr.build_model(args.parakeet_model, 2)
            clip = out / ('turn-%04d.wav' % t['turn'])
            fleet.command(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1', '-ss', str(t['start_s']), '-t', str(t['end_s'] - t['start_s']), '-i', str(args.batch / 'original.mp3'), '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', '-y', str(clip)])
            a, b, duration, windows = fleet.recognize(whisper, para, clip)
            rows.append({'turn': t['turn'], 'text': t['text'], 'clipSha256': fleet.digest(clip), 'duration': duration,
                         'whisperWords': a, 'parakeetWords': b, 'parakeetWindows': windows,
                         'passed': exact(t['text'], a) and exact(t['text'], b)})
            cache.save_turn(out, t['turn'], key, rows[-1])
            if args.resume:
                print(json.dumps({'progress': 'turn-reviewed', 'turn': t['turn'], 'completed': len(rows), 'total': len(timeline),
                                  'passed': rows[-1]['passed'], 'output': str(out)}), flush=True)
        validate(args.batch, binding)
        if initial != {n: fleet.digest(p) for n, p in input_paths(args.batch, binding).items()}:
            raise ValueError('Inputs changed during review')
        if (key, identity) != cache.fingerprint([args.binding, *input_paths(args.batch, binding).values()],
                                               (args.whisper_model, args.parakeet_model)):
            raise ValueError('Inputs, helpers or models changed during review')
        cache.immutable(out / 'results.json', {'schema': 'new-lesson-segment-review-v1', 'passed': False,
                   'segmentAsrPassed': all(r['passed'] for r in rows), 'inputs': initial,
                   'reviewFingerprint': key, 'parakeetWindowingAlgorithm': fleet.asr.WINDOWING_ALGORITHM,
                   'timelineResolution': timeline_resolution,
                   'limitations': ['Audio outside speech timeline and actual pauses are not audited', 'No editorial or human listening approval'],
                   'binding': binding, 'bindingSha256': fleet.digest(args.binding), 'whisperRevision': '536b0662742c02347bc0e980a01041f333bce120',
                   'parakeetRevision': fleet.asr.MODEL_REVISION, 'humanListeningReview': False, 'turns': rows})
        print(json.dumps({'output': str(out), 'passed': False, 'segmentAsrPassed': all(r['passed'] for r in rows)}))


if __name__ == '__main__':
    main()
