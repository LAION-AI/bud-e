"""Private fail-closed mixed-source diagnostic renderer; never publish/adopt.

No clip samples are trimmed and no fades are applied. Every clip must begin
and end in measured quiet. The final recording must pass fresh local dual-ASR,
exact timeline, declared pauses and whole-audio quiet checks before proof.json
is written. Existing reviewed source clips and lessons are never modified.
"""
import argparse
import fcntl
import hashlib
import importlib.util
import json
import math
import numbers
import os
from pathlib import Path
import re
import wave
import podcast_clip_pcm

HERE = Path(__file__).resolve().parent
def load(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    obj = importlib.util.module_from_spec(spec); spec.loader.exec_module(obj); return obj

preflight = load('splice_render_preflight', 'preflight-new-lesson-splice.py')
audit = load('splice_whole_audit', 'audit-new-lesson-whole-audio.py')
live = load('splice_live_models', 'diagnose-new-lesson-live-asr.py')
fleet = audit.fleet
RATE = 48000
MAX_FRAMES = RATE * 1200


def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def assemble(episode, checked, output, recognize, recheck, context):
    """Diagnostic rendering core; production supplies fixed verifier/models."""
    preflight.check_revision_context(episode,checked,checked.get('sourceBindingSha256'))
    output = Path(output)
    if output.exists() or output.is_symlink(): raise ValueError('Output already exists')
    turns = episode.get('turns')
    clips = checked.get('clips')
    if (not isinstance(turns, list) or not isinstance(clips, list) or not clips or
            [x['turn'] for x in clips] != [i for i, t in enumerate(turns) if t.get('type') == 'speech']):
        raise ValueError('Incomplete or reordered preflight contributions')
    by_turn = {x['turn']: x for x in clips}
    wav_path = output / 'assembled.wav'; os.mkdir(output, 0o700)
    timeline, model_turns, pause_intervals, refs, seen = [], [], [], [], set()
    clip_edits = []
    frame = 0
    with wave.open(str(wav_path), 'wb') as wav:
        wav.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
        for index, turn in enumerate(turns):
            if turn == {'type': 'pause', 'duration_ms': 2000}:
                start = frame; frame += 2 * RATE
                if frame > MAX_FRAMES: raise ValueError('Splice too long')
                wav.writeframesraw(b'\0\0' * (2 * RATE))
                model_turns.append({'type': 'pause', 'duration_ms': 2000})
                pause_intervals.append((start / RATE, frame / RATE))
                continue
            if turn.get('type') != 'speech': raise ValueError('Unexpected source turn')
            contribution = by_turn[index]
            if contribution.get('speaker') != turn.get('speaker'):
                raise ValueError('Speaker mismatch')
            if contribution.get('origin') == 'original':
                parts = [{'clipPath': contribution['clipPath'], 'clipSha256': contribution['clipSha256'],
                          'speaker': contribution['speaker'], 'text': contribution['text']}]
                if contribution['text'] != turn['text']: raise ValueError('Changed original text')
            elif contribution.get('origin') == 'retake':
                parts = contribution.get('chunks')
                if not isinstance(parts, list) or not parts or ' '.join(x.get('text', '') for x in parts) != contribution.get('text'):
                    raise ValueError('Retake chunks do not match reviewed text')
                if contribution['text'] != turn['text'] and not contribution.get('revision'):
                    raise ValueError('Changed retake lacks reviewed revision')
            else:
                raise ValueError('Unknown contribution origin')
            for part in parts:
                path = Path(part['clipPath'])
                if (path.is_symlink() or not path.is_file() or digest(path) != part.get('clipSha256') or
                        part.get('speaker') != turn['speaker'] or not isinstance(part.get('text'), str) or not part['text']):
                    raise ValueError('Changed source clip or speaker')
                if part['clipSha256'] in seen: raise ValueError('Reusing an identical clip is not permitted')
                seen.add(part['clipSha256'])
                samples = fleet.samples(path); duration = len(samples) / 16000
                quiet = fleet.cleanup.quiet_intervals(samples, minimum=.01)
                raw = fleet.command(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1', '-i', str(path),
                                     '-ar', str(RATE), '-ac', '1', '-f', 's16le', '-'])
                if not raw or len(raw) % 2 or digest(path) != part['clipSha256']:
                    raise ValueError('Clip changed during untrimmed resampling')
                if abs(len(raw) / 2 / RATE - duration) > .02:
                    raise ValueError('Resampled duration invalid or splice too long')
                raw, finishing = podcast_clip_pcm.finish(samples, raw, fleet.cleanup, RATE)
                if finishing:
                    clip_edits.append({'clipSha256': part['clipSha256'], 'sourceTurn': index, **finishing})
                count = len(raw) // 2
                if frame + count > MAX_FRAMES:
                    raise ValueError('Splice too long')
                start = frame; frame += count; wav.writeframesraw(raw)
                model_index = len(model_turns)
                model_turns.append({'type': 'speech', 'speaker': turn['speaker'], 'text': part['text']})
                timeline.append({'turn': model_index, 'sourceTurn': index, 'speaker': turn['speaker'],
                                 'text': part['text'], 'start_s': start / RATE, 'end_s': frame / RATE,
                                 'startFrame': start, 'endFrame': frame, 'clipSha256': part['clipSha256']})
                refs.append({'path': str(path), 'sha256': part['clipSha256']})
    os.chmod(wav_path, 0o600)
    samples = fleet.samples(wav_path); duration = len(samples) / 16000
    if abs(duration - frame / RATE) > .02: raise ValueError('Rendered duration mismatch')
    quiet = fleet.cleanup.quiet_intervals(samples, minimum=.01)
    for a, b in quiet:
        if b - a > 1:
            matching = [(x, y) for x, y in pause_intervals if a <= x + .011 and b >= y - .011]
            if len(matching) != 1 or b - a > 2.5:
                raise ValueError('Unexpected or excessive long quiet')
    assembled_sha = digest(wav_path)
    first, second = recognize(wav_path)
    # Preserve expensive raw recognition even if a later diagnostic holds.
    # This is explicitly not a passed proof or permission to publish.
    with open(output / 'raw-whole-asr.json', 'x') as stream:
        json.dump({'audioSha256': assembled_sha, 'context': context, 'timeline': timeline,
                   'modelTurns': model_turns, 'whisperWords': first, 'parakeetWords': second,
                   'releaseApproved': False, 'humanListeningReview': False}, stream, ensure_ascii=False)
    os.chmod(output / 'raw-whole-asr.json', 0o600)
    # Require monotonic nonoverlapping timestamp evidence in addition to exact text.
    for words in (first, second):
        if not isinstance(words, list): raise ValueError('Missing whole-audio ASR')
        previous = None
        for word in words:
            if not audit.valid_word_order(word, previous):
                raise ValueError('Invalid whole-ASR timing: ' + repr((word, previous)))
            previous = word
    equivalences = audit.source_variants.from_checked(episode, checked, fleet.review)
    analysis = audit.evaluate({'turns': model_turns}, timeline, duration, quiet, first, second, equivalences,
                              verified_sources=checked)
    if recheck() != checked or digest(wav_path) != assembled_sha or any(digest(x['path']) != x['sha256'] for x in refs):
        raise ValueError('Source evidence changed during assembly')
    data = {'schema': 'new-lesson-mixed-splice-diagnostic-v1', 'sampleRate': RATE, 'totalFrames': frame,
            'audioSha256': assembled_sha, 'sourceBindingSha256': checked['sourceBindingSha256'],
            'sourceSegmentReviewSha256': checked['sourceSegmentReviewSha256'], 'timeline': timeline,
            'sourceContributions': checked['clips'],
            'verificationContext': context,
            'declaredPauses': [{'start': a, 'end': b} for a, b in pause_intervals],
            'quietIntervals': quiet, 'freshWhisperWords': first, 'freshParakeetWords': second,
            'analysis': analysis, 'edits': [], 'clipEdits': clip_edits, 'diagnosticPassed': True, 'releaseApproved': False,
            'adoptionAllowed': False, 'humanListeningReview': False,
            'limitations': 'Diagnostic only; ASR, model origin and reviewer identity are not authenticated; no human listening.'}
    fd = os.open(output / 'proof.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream: json.dump(data, stream, ensure_ascii=False, indent=2)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('batch', 'binding', 'segment-review', 'choices', 'fleet-work', 'pins', 'source-selection', 'model-baseline', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--task-id', required=True); parser.add_argument('--choices-sha256', required=True)
    parser.add_argument('--model-baseline-sha256', required=True)
    args = parser.parse_args(); preflight.limits.check_limits()
    inputs = (args.batch, args.binding, args.segment_review, args.choices, args.fleet_work, args.pins, args.source_selection, args.model_baseline)
    if any(not p.is_absolute() or p.is_symlink() or not p.exists() or not p.resolve().is_relative_to(preflight.PRIVATE.resolve()) for p in inputs):
        raise ValueError('Private production inputs required')
    for p in (args.binding, args.segment_review, args.choices, args.pins, args.source_selection, args.model_baseline):
        if not p.is_file() or p.stat().st_mode & 0o077 or p.parent.stat().st_mode & 0o077: raise ValueError('Evidence must be private')
    if (not args.output.is_absolute() or args.output.exists() or args.output.is_symlink() or
            not args.output.resolve().is_relative_to(preflight.PRIVATE.resolve()) or not args.output.parent.is_dir() or
            args.output.parent.stat().st_mode & 0o077 or args.output.resolve().is_relative_to(args.fleet_work.resolve()) or
            args.output.resolve().is_relative_to(args.batch.resolve())):
        raise ValueError('New private output outside source/Fleet required')
    if not re.fullmatch(r'[0-9a-f]{64}', args.choices_sha256) or digest(args.choices) != args.choices_sha256:
        raise ValueError('Choices SHA mismatch')
    if not (live.WHISPER / 'model.bin').is_file() or not (live.PARAKEET / 'encoder-model.int8.onnx').is_file():
        raise ValueError('Pinned local models must already exist')
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', OMP_NUM_THREADS='2', OPENBLAS_NUM_THREADS='2', MKL_NUM_THREADS='2')
    with open(preflight.PRIVATE / '.fleet-retake-review.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        def check():
            if digest(args.choices) != args.choices_sha256: raise ValueError('Choices changed')
            return preflight.check(args.batch, args.binding, args.segment_review, args.choices, args.fleet_work,
                                   args.task_id, args.pins, args.source_selection)
        checked = check()
        binding = preflight.read(args.binding); episode, _ = preflight.review.validate(args.batch, binding)
        live.verify_model_baseline(args.model_baseline, args.model_baseline_sha256)
        model_hash = live.fingerprint([], (live.WHISPER, live.PARAKEET))
        from faster_whisper import WhisperModel
        whisper = WhisperModel(str(live.WHISPER), device='cpu', compute_type='int8', cpu_threads=2, local_files_only=True)
        para = fleet.asr.build_model(live.PARAKEET, 2)
        if live.fingerprint([], (live.WHISPER, live.PARAKEET)) != model_hash: raise ValueError('Models changed while loading')
        def recognize(path):
            import podcast_lesson_cache as cache
            key_data = {'audioSha256': digest(path), 'modelBaselineSha256': args.model_baseline_sha256,
                        'recognizers': {name: digest(HERE / name) for name in
                            ('podcast-parakeet-asr.py', 'review-fleet-podcasts.py', 'podcast_audio_cleanup.py',
                             'review-learning-podcasts.py')}}
            key = hashlib.sha256(json.dumps(key_data, sort_keys=True).encode()).hexdigest()
            parent = args.fleet_work / 'assembly-asr-cache'; parent.mkdir(mode=0o700, exist_ok=True)
            target = parent / (key + '.json')
            if target.exists():
                if target.is_symlink() or target.stat().st_mode & 0o077: raise ValueError('Unsafe ASR cache')
                saved = json.loads(target.read_bytes())
                if saved.get('identity') != key_data: raise ValueError('ASR cache belongs to different audio/models')
                return saved['whisperWords'], saved['parakeetWords']
            first, second, _, _ = fleet.recognize(whisper, para, path)
            cache.immutable(target, {'identity': key_data, 'whisperWords': first, 'parakeetWords': second,
                                     'humanListeningReview': False})
            return first, second
        def recheck():
            live.verify_model_baseline(args.model_baseline, args.model_baseline_sha256)
            if live.fingerprint([], (live.WHISPER, live.PARAKEET)) != model_hash: raise ValueError('Models changed')
            return check()
        context = {'choicesSha256': args.choices_sha256, 'modelBaselineSha256': args.model_baseline_sha256,
                   'whisperRevision': '536b0662742c02347bc0e980a01041f333bce120',
                   'parakeetRevision': fleet.asr.MODEL_REVISION}
        result = assemble(episode, checked, args.output, recognize, recheck, context)
    print(json.dumps({'output': str(args.output), 'audioSha256': result['audioSha256'], 'diagnosticPassed': True,
                      'releaseApproved': False, 'adoptionAllowed': False, 'humanListeningReview': False}))


if __name__ == '__main__': main()
