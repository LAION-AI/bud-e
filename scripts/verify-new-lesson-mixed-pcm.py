"""Independent mixed-splice PCM verifier; no release or publication authority.

This first stage independently rebuilds bytes and frame ranges from explicitly
revalidated contributions. It deliberately cannot approve an MP3 or stage it.
"""
import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import wave
import podcast_clip_pcm

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('independent_splice_preflight', HERE / 'preflight-new-lesson-splice.py')
preflight = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preflight)
fleet = preflight.review.fleet
RATE = 48000
MAX_FRAMES = RATE * 1200


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_pcm(episode, checked, wav_path, proof):
    """Compare every untrimmed source sample and exact timeline, not flags."""
    turns, clips = episode.get('turns'), checked.get('clips')
    if not isinstance(turns, list) or not isinstance(clips, list):
        raise ValueError('Invalid source episode or contributions')
    if [x.get('turn') for x in clips] != [i for i, x in enumerate(turns) if x.get('type') == 'speech']:
        raise ValueError('Contributions incomplete or reordered')
    if proof.get('schema') != 'new-lesson-mixed-splice-diagnostic-v1':
        raise ValueError('Wrong proof schema')
    if proof.get('sourceBindingSha256') != checked.get('sourceBindingSha256') or proof.get('sourceSegmentReviewSha256') != checked.get('sourceSegmentReviewSha256') or proof.get('sourceContributions') != clips:
        raise ValueError('Proof source binding differs')
    timeline, pauses, seen, frame, model_index = [], [], set(), 0, 0
    clip_edits = []
    by_turn = {x['turn']: x for x in clips}
    with wave.open(str(wav_path), 'rb') as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getcomptype()) != (1, 2, RATE, 'NONE'):
            raise ValueError('Unsupported assembled PCM')
        for index, turn in enumerate(turns):
            if turn == {'type': 'pause', 'duration_ms': 2000}:
                size = 2 * RATE
                if wav.readframes(size) != bytes(size * 2):
                    raise ValueError('Pause PCM differs')
                pauses.append({'start': frame / RATE, 'end': (frame + size) / RATE})
                frame += size; model_index += 1
                continue
            if turn.get('type') != 'speech':
                raise ValueError('Unknown source turn')
            contribution = by_turn[index]
            if contribution.get('speaker') != turn.get('speaker'):
                raise ValueError('Speaker differs')
            if contribution.get('origin') == 'original':
                if contribution.get('text') != turn.get('text'):
                    raise ValueError('Original text differs')
                parts = [contribution]
            elif contribution.get('origin') == 'retake':
                parts = contribution.get('chunks')
                if not isinstance(parts, list) or not parts or ' '.join(x.get('text', '') for x in parts) != contribution.get('text'):
                    raise ValueError('Invalid retake chunks')
                if contribution['text'] != turn['text'] and not contribution.get('revision'):
                    raise ValueError('Unreviewed revision')
            else:
                raise ValueError('Unknown contribution origin')
            for part in parts:
                path = Path(part['clipPath']); sha = part.get('clipSha256')
                if path.is_symlink() or not path.is_file() or digest(path) != sha or sha in seen or part.get('speaker') != turn['speaker'] or not part.get('text'):
                    raise ValueError('Invalid, changed or repeated clip')
                seen.add(sha)
                samples = fleet.samples(path); duration = len(samples) / 16000
                quiet = fleet.cleanup.quiet_intervals(samples, minimum=.01)
                raw = fleet.command(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1', '-i', str(path), '-ar', str(RATE), '-ac', '1', '-f', 's16le', '-'])
                if not raw or len(raw) % 2 or digest(path) != sha or abs(len(raw)/2/RATE-duration) > .02:
                    raise ValueError('Changed or invalid source PCM')
                raw, finishing = podcast_clip_pcm.finish(samples, raw, fleet.cleanup, RATE)
                if finishing:
                    clip_edits.append({'clipSha256': sha, 'sourceTurn': index, **finishing})
                count = len(raw)//2
                if frame + count > MAX_FRAMES or wav.readframes(count) != raw:
                    raise ValueError('Assembled PCM differs')
                timeline.append({'turn': model_index, 'sourceTurn': index, 'speaker': turn['speaker'], 'text': part['text'],
                                 'start_s': frame/RATE, 'end_s': (frame+count)/RATE, 'startFrame': frame,
                                 'endFrame': frame+count, 'clipSha256': sha})
                frame += count; model_index += 1
        if wav.readframes(1) or wav.getnframes() != frame:
            raise ValueError('Additional tail or invalid frame count')
    if (proof.get('audioSha256') != digest(wav_path) or proof.get('sampleRate') != RATE or
        proof.get('totalFrames') != frame or proof.get('timeline') != timeline or proof.get('declaredPauses') != pauses or
        proof.get('clipEdits', []) != clip_edits):
        raise ValueError('Audio, timeline or pause proof differs')
    return {'audioSha256': digest(wav_path), 'frames': frame, 'timeline': timeline, 'pauses': pauses}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('batch', 'binding', 'segment-review', 'choices', 'fleet-work', 'pins', 'source-selection', 'audio', 'proof'):
        parser.add_argument('--'+name, type=Path, required=True)
    for name in ('task-id', 'choices-sha256', 'proof-sha256'):
        parser.add_argument('--'+name, required=True)
    args = parser.parse_args(); preflight.limits.check_limits()
    inputs = (args.batch, args.binding, args.segment_review, args.choices, args.fleet_work, args.pins, args.source_selection, args.audio, args.proof)
    if any(not p.is_absolute() or p.is_symlink() or not p.exists() or not p.resolve().is_relative_to(preflight.PRIVATE.resolve()) for p in inputs):
        raise ValueError('Private original inputs required')
    for p in (args.binding, args.segment_review, args.choices, args.pins, args.source_selection, args.audio, args.proof):
        if not p.is_file() or p.stat().st_mode & 0o077 or p.parent.stat().st_mode & 0o077:
            raise ValueError('Evidence must be private')
    if any(not re.fullmatch(r'[0-9a-f]{64}', s) for s in (args.choices_sha256, args.proof_sha256)):
        raise ValueError('Invalid SHA pin')
    with open(preflight.PRIVATE / '.fleet-retake-review.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        def check():
            if digest(args.choices) != args.choices_sha256 or digest(args.proof) != args.proof_sha256:
                raise ValueError('Evidence pin changed')
            return preflight.check(args.batch, args.binding, args.segment_review, args.choices, args.fleet_work,
                                   args.task_id, args.pins, args.source_selection)
        checked = check()
        episode, _ = preflight.review.validate(args.batch, preflight.read(args.binding))
        result = verify_pcm(episode, checked, args.audio, preflight.read(args.proof))
        if check() != checked or verify_pcm(episode, checked, args.audio, preflight.read(args.proof)) != result:
            raise ValueError('Inputs changed during verification')
    print(json.dumps({'pcmReconstructed': True, 'audioSha256': result['audioSha256'], 'mp3Verified': False,
                      'releaseApproved': False, 'adoptionAllowed': False}))


if __name__ == '__main__':
    main()
