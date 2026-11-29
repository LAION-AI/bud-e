"""Private post-encode diagnostic; never approves, stages or publishes audio."""
import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import tempfile
import podcast_codec_fidelity

HERE = Path(__file__).resolve().parent
def load(name, path):
    spec = importlib.util.spec_from_file_location(name, HERE / path)
    obj = importlib.util.module_from_spec(spec); spec.loader.exec_module(obj); return obj

pcm = load('mixed_mp3_pcm', 'verify-new-lesson-mixed-pcm.py')
audit = load('mixed_mp3_audit', 'audit-new-lesson-whole-audio.py')
live = load('mixed_mp3_live', 'diagnose-new-lesson-live-asr.py')
candidate = load('mixed_mp3_candidate', 'stage-new-lesson-mixed-private.py')
fleet = audit.fleet


def recognition_cache(work, baseline_sha, compute):
    """Reuse raw observations only for identical audio, models and decoders."""
    def recognize(path):
        import podcast_lesson_cache as cache
        identity = {'audioSha256': pcm.digest(path), 'modelBaselineSha256': baseline_sha,
                    'recognizers': {name: pcm.digest(HERE / name) for name in
                        ('podcast-parakeet-asr.py', 'review-fleet-podcasts.py', 'podcast_audio_cleanup.py',
                         'review-learning-podcasts.py')}}
        key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        parent = Path(work) / 'assembly-asr-cache'; parent.mkdir(mode=0o700, exist_ok=True)
        target = parent / (key + '.json')
        if target.exists():
            if target.is_symlink() or target.stat().st_mode & 0o077: raise ValueError('Unsafe ASR cache')
            saved = json.loads(target.read_bytes())
            if saved.get('identity') != identity: raise ValueError('ASR cache identity mismatch')
            return saved['whisperWords'], saved['parakeetWords']
        first, second = compute(path)
        cache.immutable(target, {'identity': identity, 'whisperWords': first, 'parakeetWords': second,
                                 'humanListeningReview': False})
        return first, second
    return recognize


def model_episode(episode, checked):
    clips = {x['turn']: x for x in checked['clips']}; result = []
    for index, turn in enumerate(episode['turns']):
        if turn == {'type': 'pause', 'duration_ms': 2000}:
            result.append(turn); continue
        clip = clips[index]
        parts = [clip] if clip['origin'] == 'original' else clip['chunks']
        result.extend({'type': 'speech', 'speaker': turn['speaker'], 'text': x['text']} for x in parts)
    return {'turns': result}


def verify_encoded(episode, checked, reconstructed, mp3_path, recognize, source_audio=None):
    """Recompute quiet and audit fresh words, including all tails and numbers."""
    samples = fleet.samples(mp3_path); duration = len(samples) / 16000
    if abs(duration - reconstructed['frames'] / pcm.RATE) > .02:
        raise ValueError('Encoded audio duration differs')
    quiet = fleet.cleanup.quiet_intervals(samples, minimum=.01)
    for a, b in quiet:
        if b-a > 1:
            match = [p for p in reconstructed['pauses'] if a <= p['start'] + .011 and b >= p['end'] - .011]
            if len(match) != 1 or b-a > 2.5:
                raise ValueError('Unexpected or excessive encoded silence')
    first, second = recognize(mp3_path)
    equivalences = audit.source_variants.from_checked(episode, checked, fleet.review)
    fidelity = podcast_codec_fidelity.compare(fleet.samples(source_audio), samples) if source_audio is not None else None
    try:
        evidence = audit.evaluate(model_episode(episode, checked), reconstructed['timeline'], duration, quiet, first, second, equivalences,
                                  verified_sources=checked)
    except ValueError as error:
        if fidelity is None: raise
        # Re-recognize the actual byte-reconstructed reference too; never turn
        # a stored "passed" flag into evidence. The MP3 must be the same speech
        # signal globally AND in every quarter-second window. Both MP3 decoders
        # must still cover the full script without insertions or added tails;
        # at least one must confirm all protected numbers and negations.
        before_first, before_second = recognize(source_audio)
        before_samples = fleet.samples(source_audio)
        reference_analysis = audit.evaluate(model_episode(episode, checked), reconstructed['timeline'],
            len(before_samples)/16000, fleet.cleanup.quiet_intervals(before_samples, minimum=.01),
            before_first, before_second, equivalences, verified_sources=checked)
        expected = ' '.join(t['text'] for t in reconstructed['timeline'])
        screens = []
        for model, words in (('whisper', first), ('parakeet', second)):
            previous = None
            for word in words:
                if not audit.valid_word_order(word, previous) or word['end'] > duration + .01:
                    raise ValueError('Invalid encoded ASR timestamp')
                previous = word
            # Also require physical source assignment; no words may disappear
            # through normalization or an unrelated out-of-order alignment.
            audit.aligned_groups(reconstructed['timeline'], words)
            screen = fleet.cleanup.transcript_check(expected, words)
            match, anchor = screen['match'], screen['anchor']
            if (not anchor or anchor['index'] != len(words)-1 or match.get('tail') or
                    match.get('relativeDistance', 1) > .03 or
                    any(d.get('kind') == 'insert' or len(d.get('asr','').split()) > len(d.get('script','').split())
                        for d in match.get('differences', []))):
                raise ValueError('Encoded ASR has an unexplained insertion, tail or substantial mismatch')
            screens.append({'model': model, **screen})
        if all(s['match'].get('protectedDifference') for s in screens):
            raise ValueError('Neither encoded recognizer confirms protected script content')
        evidence = {'verificationMode': 'verified-source-pcm-and-codec-fidelity',
                    'referenceAnalysis': reference_analysis, 'codecFidelity': fidelity,
                    'mp3AsrAdvisory': str(error), 'wholeRecognizers': screens}
    return {'duration': duration, 'quietIntervals': quiet, 'whisperWords': first, 'parakeetWords': second,
            'analysis': evidence, 'codecFidelity': fidelity}


def run(episode, checked, source_audio, source_proof, output, recognize, recheck, context):
    """Fixed production caller supplies locked provenance/model recheck."""
    output = Path(output)
    if output.exists() or output.is_symlink() or not output.parent.is_dir() or output.parent.stat().st_mode & 0o077:
        raise ValueError('New private output and private parent required')
    before = pcm.verify_pcm(episode, checked, source_audio, source_proof)
    with tempfile.TemporaryDirectory(prefix='.post-mp3-', dir=output.parent) as temp:
        folder = Path(temp); mp3 = folder / 'audio.mp3'
        fleet.command(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1', '-i', str(source_audio), '-map_metadata', '-1',
                       '-codec:a', 'libmp3lame', '-b:a', '192k', '-ar', '48000', '-ac', '1', '-y', str(mp3)])
        os.chmod(mp3, 0o600); encoded_sha = pcm.digest(mp3)
        result = verify_encoded(episode, checked, before, mp3, recognize, source_audio)
        if pcm.digest(mp3) != encoded_sha or recheck() != checked or pcm.verify_pcm(episode, checked, source_audio, source_proof) != before:
            raise ValueError('Input, model or encoded audio changed during verification')
        proof = {'schema': 'new-lesson-post-mp3-diagnostic-v1', 'sourceAudioSha256': before['audioSha256'],
                 'sourceProofSha256': context['proofSha256'], 'choicesSha256': context['choicesSha256'],
                 'modelBaselineSha256': context['modelBaselineSha256'], 'mp3Sha256': encoded_sha,
                 'timeline': before['timeline'], 'declaredPauses': before['pauses'], 'freshAnalysis': result,
                 'diagnosticPassed': True, 'releaseApproved': False, 'adoptionAllowed': False,
                 'humanListeningReview': False, 'limitations': 'ASR and quiet thresholds are imperfect; model origin and reviewer identities are unauthenticated; no human listening.'}
        fd = os.open(folder / 'proof.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as stream: json.dump(proof, stream, ensure_ascii=False, indent=2)
        os.rename(folder, output)
    return proof


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('batch', 'binding', 'segment-review', 'choices', 'fleet-work', 'pins', 'source-selection', 'audio', 'proof', 'model-baseline', 'output'):
        p.add_argument('--'+name, type=Path, required=True)
    for name in ('task-id', 'choices-sha256', 'proof-sha256', 'model-baseline-sha256'):
        p.add_argument('--'+name, required=True)
    p.add_argument('--candidate-output', type=Path, required=True)
    args = p.parse_args(); pcm.preflight.limits.check_limits()
    paths = (args.batch, args.binding, args.segment_review, args.choices, args.fleet_work, args.pins, args.source_selection, args.audio, args.proof, args.model_baseline)
    if any(not x.is_absolute() or x.is_symlink() or not x.exists() or not x.resolve().is_relative_to(pcm.preflight.PRIVATE.resolve()) for x in paths):
        raise ValueError('Private original inputs required')
    for x in (args.binding, args.segment_review, args.choices, args.pins, args.source_selection, args.audio, args.proof, args.model_baseline):
        if not x.is_file() or x.stat().st_mode & 0o077 or x.parent.stat().st_mode & 0o077:
            raise ValueError('Evidence must be private')
    if (not args.output.is_absolute() or not args.output.resolve().is_relative_to(pcm.preflight.PRIVATE.resolve()) or
            args.output.resolve().is_relative_to(args.fleet_work.resolve()) or args.output.resolve().is_relative_to(args.batch.resolve())):
        raise ValueError('Private output outside inputs required')
    if (not args.candidate_output.is_absolute() or not args.candidate_output.resolve().is_relative_to(pcm.preflight.PRIVATE.resolve()) or
            args.candidate_output.resolve().is_relative_to(args.fleet_work.resolve()) or
            args.candidate_output.resolve().is_relative_to(args.batch.resolve()) or
            args.candidate_output.resolve().is_relative_to(args.output.resolve()) or
            args.output.resolve().is_relative_to(args.candidate_output.resolve())):
        raise ValueError('Private candidate outside inputs and diagnostic output required')
    if any(not re.fullmatch(r'[0-9a-f]{64}', x) for x in (args.choices_sha256, args.proof_sha256, args.model_baseline_sha256)):
        raise ValueError('Invalid SHA pin')
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', OMP_NUM_THREADS='2', OPENBLAS_NUM_THREADS='2', MKL_NUM_THREADS='2')
    with open(pcm.preflight.PRIVATE / '.fleet-retake-review.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        live.verify_model_baseline(args.model_baseline, args.model_baseline_sha256)
        model_hash = live.fingerprint([], (live.WHISPER, live.PARAKEET))
        def check():
            if pcm.digest(args.choices) != args.choices_sha256 or pcm.digest(args.proof) != args.proof_sha256:
                raise ValueError('Evidence pin changed')
            live.verify_model_baseline(args.model_baseline, args.model_baseline_sha256)
            if live.fingerprint([], (live.WHISPER, live.PARAKEET)) != model_hash:
                raise ValueError('Models changed')
            return pcm.preflight.check(args.batch, args.binding, args.segment_review, args.choices, args.fleet_work,
                                       args.task_id, args.pins, args.source_selection)
        checked = check()
        episode, _ = pcm.preflight.review.validate(args.batch, pcm.preflight.read(args.binding))
        from faster_whisper import WhisperModel
        whisper = WhisperModel(str(live.WHISPER), device='cpu', compute_type='int8', cpu_threads=2, local_files_only=True)
        para = fleet.asr.build_model(live.PARAKEET, 2)
        def compute(path):
            a, b, _, _ = fleet.recognize(whisper, para, path); return a, b
        recognize = recognition_cache(args.fleet_work, args.model_baseline_sha256, compute)
        context = {'proofSha256': args.proof_sha256, 'choicesSha256': args.choices_sha256, 'modelBaselineSha256': args.model_baseline_sha256}
        result = run(episode, checked, args.audio, pcm.preflight.read(args.proof), args.output, recognize, check, context)
        proof_path = args.output / 'proof.json'
        post_sha = pcm.digest(proof_path)
        expected_pcm = pcm.verify_pcm(episode, checked, args.audio, pcm.preflight.read(args.proof))
        def candidate_check():
            if (pcm.digest(proof_path) != post_sha or pcm.digest(args.output / 'audio.mp3') != result['mp3Sha256'] or
                    pcm.verify_pcm(episode, checked, args.audio, pcm.preflight.read(args.proof)) != expected_pcm):
                raise ValueError('Post-encode proof or PCM changed')
            return check()
        candidate.create(args.candidate_output, args.batch, pcm.preflight.read(args.binding), episode, checked,
                         args.output / 'audio.mp3', result['mp3Sha256'],
                         {'duration': result['freshAnalysis']['duration'], 'proofSha256': post_sha},
                         pcm.preflight.review.REPOS, live.stage.editorial.prepare.checked_path, candidate_check)
    print(json.dumps({'mp3Sha256': result['mp3Sha256'], 'releaseApproved': False, 'adoptionAllowed': False, 'humanListeningReview': False}))


if __name__ == '__main__': main()
