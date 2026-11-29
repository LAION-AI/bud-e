"""One restartable verified montage/encode/flat-asset step; no metadata edits.

Consumes a complete source-bound choices plan. Every real stage invokes the
existing constrained provenance/DSP/ASR verifier, not stored pass flags. Public
assets are immutable and installed only by the fresh candidate verifier. The
last state is assets-ready-awaiting-metadata: never claim that as published.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time

import podcast_lesson_cache as cache

HERE = Path(__file__).resolve().parent
PRIVATE = Path('/mnt/md3/spirit/bude-podcast-production')
PYTHON = PRIVATE / 'audio-cleanup-20261115/venv/bin/python'
PUBLIC = Path('/var/lib/bude-learning-audio')
HELPERS = ('preflight-new-lesson-splice.py', 'render-new-lesson-splice.py', 'verify-new-lesson-mixed-pcm.py',
           'verify-new-lesson-mixed-mp3.py', 'verify-new-lesson-mixed-candidate.py', 'stage-new-lesson-mixed-private.py',
           'publish-new-lesson-flat-assets.py', 'verify-new-lesson-original-decision.py',
           'verify-new-lesson-retake-evidence.py', 'audit-new-lesson-whole-audio.py', 'podcast_source_variants.py',
           'activate-verified-lesson.py', 'verify-published-lesson-browser.py', 'podcast_clip_pcm.py',
           'diagnose-new-lesson-live-asr.py', 'podcast_decode_cache.py', 'podcast_codec_fidelity.py')

POST_ONLY_HELPERS = {'verify-new-lesson-mixed-mp3.py', 'verify-new-lesson-mixed-candidate.py',
                     'podcast_codec_fidelity.py', 'activate-verified-lesson.py', 'verify-published-lesson-browser.py',
                     'publish-new-lesson-flat-assets.py', 'stage-new-lesson-mixed-private.py'}


class AssemblyHold(ValueError):
    """A deterministic content/source failure needs changed evidence, not retries."""


def diagnostic_hold(log):
    text = Path(log).read_bytes()[-8000:].decode(errors='replace')
    reasons = ('Whole ASR has a number/negation, extra-tail or substantive discrepancy',
               'Neither whole recognizer confirms all individually reviewed source text',
               'Whole-audio ASR mismatch, repetition, or tail',
               'Clip boundaries are not safely quiet',
               'Encoded ASR has an unexplained insertion, tail or substantial mismatch',
               'Neither encoded recognizer confirms protected script content')
    for reason in reasons:
        if re.search(r'^ValueError: ' + re.escape(reason) + r'\s*$', text, re.MULTILINE):
            return reason
    return None


def read(path): return json.loads(Path(path).read_bytes())


def save(path, value):
    import tempfile
    fd, temporary = tempfile.mkstemp(prefix='.assembly-state-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


def identity(plan_path, baseline):
    plan = read(plan_path)
    names = ('choicesPath', 'sourceBindingPath', 'sourceSegmentReviewPath', 'pins', 'sourceSelection')
    value = {'inputs': {name: cache.digest(plan[name]) for name in names}, 'modelBaselineSha256': cache.digest(baseline),
             'helpers': {name: cache.digest(HERE / name) for name in (*cache.HELPERS, *HELPERS)}}
    encoded = json.dumps(value, sort_keys=True).encode()
    return hashlib.sha256(encoded).hexdigest(), value


def options(values):
    result = []
    for key, value in values.items(): result += ['--' + key.replace('_', '-'), str(value)]
    return result


def reusable_pcm(directory, bound):
    """Reuse unchanged rendering only as input to a NEW independent PCM check.

    Updating post-encode tools does not require synthesizing or rendering again.
    Never inherit approval, encoded candidates, or a completed verification.
    """
    if not all(k in bound for k in ('inputs', 'helpers', 'modelBaselineSha256')): return None
    for old in sorted(directory.parent.glob('*/state.json'), key=lambda p:p.stat().st_mtime, reverse=True):
        if old.parent == directory: continue
        try:
            previous = read(old.parent / 'inputs.json'); state = read(old)
            if (previous.get('inputs') != bound['inputs'] or previous.get('modelBaselineSha256') != bound['modelBaselineSha256'] or
                    {k:v for k,v in previous.get('helpers',{}).items() if k not in POST_ONLY_HELPERS} !=
                    {k:v for k,v in bound['helpers'].items() if k not in POST_ONLY_HELPERS}): continue
            output = Path(state['pcmOutput']); proof = read(output / 'proof.json')
            if (output.is_symlink() or not output.resolve().is_relative_to(directory.parent.resolve()) or
                    proof.get('schema') != 'new-lesson-mixed-splice-diagnostic-v1' or
                    cache.digest(output / 'assembled.wav') != proof.get('audioSha256')): continue
            return {'pcmOutput': str(output), 'reusedPcmFromState': str(old), 'lastCompletePhase': 'pcm-ready'}
        except (OSError, ValueError, KeyError, TypeError): continue
    return None


def stage_command(plan, work, baseline, state, directory):
    common = {'batch': plan['batch'], 'binding': plan['sourceBindingPath'], 'segment_review': plan['sourceSegmentReviewPath'],
              'choices': plan['choicesPath'], 'fleet_work': work, 'pins': plan['pins'], 'source_selection': plan['sourceSelection'],
              'task_id': plan['taskId'], 'choices_sha256': cache.digest(plan['choicesPath'])}
    phase = state.get('lastCompletePhase', 'new')
    attempt = str(time.time_ns())
    if phase == 'new':
        output = directory / ('pcm-' + attempt)
        return 'render', [str(PYTHON), str(HERE / 'render-new-lesson-splice.py'), *options(common),
                          *options({'model_baseline': baseline, 'model_baseline_sha256': cache.digest(baseline), 'output': output})], {'pcmOutput': str(output)}
    common.update(audio=Path(state['pcmOutput']) / 'assembled.wav', proof=Path(state['pcmOutput']) / 'proof.json',
                  proof_sha256=cache.digest(Path(state['pcmOutput']) / 'proof.json'))
    if phase == 'pcm-ready':
        return 'verify-pcm', [str(PYTHON), str(HERE / 'verify-new-lesson-mixed-pcm.py'), *options(common)], {}
    common.update(model_baseline=baseline, model_baseline_sha256=cache.digest(baseline))
    if phase == 'pcm-verified':
        output = directory / ('mp3-' + attempt); candidate = directory / ('candidate-' + attempt)
        return 'encode', [str(PYTHON), str(HERE / 'verify-new-lesson-mixed-mp3.py'), *options(common),
                          *options({'output': output, 'candidate_output': candidate})], {'mp3Output': str(output), 'candidateOutput': str(candidate)}
    if phase == 'candidate-ready':
        candidate = Path(state['candidateOutput']) / 'candidate.json'; post = Path(state['mp3Output']) / 'proof.json'
        patch = directory / ('metadata-' + attempt + '.patch')
        common.update(candidate=candidate, candidate_sha256=cache.digest(candidate), post_proof=post,
                      post_proof_sha256=cache.digest(post), patch_output=patch)
        return 'verify-and-install-flat-assets', [str(PYTHON), str(HERE / 'verify-new-lesson-mixed-candidate.py'),
                                                 *options(common), '--publish-flat-assets'], {'metadataPatch': str(patch)}
    raise ValueError('Unknown completed assembly phase')


def execute(command, log):
    result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=7200, check=False)
    fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(result.stdout); stream.write(b'\nSTDERR\n'); stream.write(result.stderr)
    if result.returncode:
        if b'BlockingIOError' in result.stderr or b'Resource temporarily unavailable' in result.stderr:
            raise BlockingIOError('Shared ASR lock busy')
        reason = diagnostic_hold(log)
        if reason: raise AssemblyHold(reason + '; see ' + str(log))
        raise ValueError('Assembly subprocess failed; see ' + str(log))
    return json.loads(result.stdout.decode().splitlines()[-1])


def finish(stage, payload, generated):
    if stage == 'render':
        proof = read(Path(generated['pcmOutput']) / 'proof.json')
        if (proof.get('schema') != 'new-lesson-mixed-splice-diagnostic-v1' or proof.get('diagnosticPassed') is not True or
                cache.digest(Path(generated['pcmOutput']) / 'assembled.wav') != proof.get('audioSha256')):
            raise ValueError('Rendered PCM lacks actual complete proof')
        return 'pcm-ready'
    if stage == 'verify-pcm':
        if payload.get('pcmReconstructed') is not True:
            raise ValueError('PCM was not independently reconstructed')
        return 'pcm-verified'
    if stage == 'encode':
        proof = read(Path(generated['mp3Output']) / 'proof.json'); candidate = read(Path(generated['candidateOutput']) / 'candidate.json')
        if (proof.get('schema') != 'new-lesson-post-mp3-diagnostic-v1' or proof.get('diagnosticPassed') is not True or
                candidate.get('schema') != 'new-lesson-mixed-private-candidate-v1' or
                candidate.get('postEncodeProofSha256') != cache.digest(Path(generated['mp3Output']) / 'proof.json') or
                candidate.get('mp3Sha256') != cache.digest(Path(generated['mp3Output']) / 'audio.mp3')):
            raise ValueError('Encoded candidate is not bound to its fresh proof')
        return 'candidate-ready'
    if stage == 'verify-and-install-flat-assets':
        publication = payload.get('publication', {})
        patch = Path(generated['metadataPatch'])
        if (payload.get('reconstructed') is not True or not patch.is_file() or not publication or
                cache.digest(patch) != publication.get('patchSha256')):
            raise ValueError('Flat files and metadata patch were not produced by the fresh verifier')
        for key, suffix in (('audio', 'mp3'), ('transcript', 'txt')):
            name = publication.get(key, '')
            match = re.fullmatch(r'sha256-([0-9a-f]{64})\.' + suffix, name)
            if not match or cache.digest(PUBLIC / name) != match.group(1):
                raise ValueError('Published flat asset bytes differ')
        return 'assets-ready-awaiting-metadata'
    raise ValueError('Unknown assembly step')


def step(plan_path, work, output_parent, runner=execute, retry_held=False):
    plan = read(plan_path)
    if (plan.get('schema') != 'new-lesson-montage-plan-v1' or plan.get('unresolvedSourceTurns') or
            plan.get('candidateCoverage') != plan.get('requiredSpeechTurns') or not plan.get('choicesPath')):
        return {'phase': 'awaiting-complete-turn-choices', 'releaseApproved': False}
    baseline = work / 'local-model-fingerprint-v1.json'; key, bound = identity(plan_path, baseline)
    directory = output_parent / plan['taskId'] / key; directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    cache.immutable(directory / 'inputs.json', bound)
    state_path = directory / 'state.json'
    state = read(state_path) if state_path.exists() else {'lastCompletePhase': 'new', 'inputKey': key, 'attempts': 0,
                                                       **(reusable_pcm(directory, bound) or {})}
    if state.get('lastCompletePhase') in ('assets-ready-awaiting-metadata', 'published'):
        return {'taskId': plan['taskId'], 'assemblyStatePath': str(state_path), **state}
    if state.get('phase') == 'error-backoff' and not retry_held:
        logs = sorted(directory.glob('step-*.log'), key=lambda p:p.stat().st_mtime, reverse=True)
        reason = diagnostic_hold(logs[0]) if logs else None
        if reason:
            state.update(phase='held-quality-review', errorClass='AssemblyHold', diagnosticReason=reason,
                         resumeHint='Repair the flagged source/evidence; changed inputs resume automatically, or explicitly use --retry-held')
            state.pop('retryAfter', None); save(state_path, state)
    if state.get('phase') == 'held-quality-review' and not retry_held:
        return {'taskId': plan['taskId'], 'assemblyStatePath': str(state_path), **state}
    if state.get('retryAfter', 0) > time.time() and not retry_held:
        return {'taskId': plan['taskId'], 'assemblyStatePath': str(state_path), **state}
    try:
        stage, command, generated = stage_command(plan, work, baseline, state, directory)
        state.update(phase='running-' + stage, attempts=state.get('attempts', 0) + 1, generated=generated,
                     metadataApplied=False, releaseApproved=False, humanListeningReview=False)
        save(state_path, state)
        log = directory / ('step-' + stage + '-' + str(time.time_ns()) + '.log')
        payload = runner(command, log)
        if identity(plan_path, baseline) != (key, bound):
            raise ValueError('Inputs or verification helpers changed during assembly')
        completed = finish(stage, payload, generated)
        state.update(generated, phase=completed, lastCompletePhase=completed, lastResult=payload, attempts=0)
        state.pop('retryAfter', None); state.pop('error', None)
    except AssemblyHold as error:
        state.update(phase='held-quality-review', errorClass=type(error).__name__, error=str(error),
                     diagnosticReason=str(error).split('; see ', 1)[0],
                     resumeHint='Repair the source/evidence or explicitly use --retry-held; no approval has been granted')
        state.pop('retryAfter', None)
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        state.update(phase='error-backoff', errorClass=type(error).__name__, error=str(error),
                     retryAfter=time.time() + min(1800, 30 * 2 ** min(int(state.get('attempts', 1)) - 1, 6)))
    save(state_path, state)
    return {'taskId': plan['taskId'], 'assemblyStatePath': str(state_path), **state}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('plan', 'work', 'output-parent'): parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--retry-held', action='store_true', help='Explicitly recheck one held plan, without bypassing any verification')
    args = parser.parse_args(); os.umask(0o077)
    for path in (args.plan, args.work, args.output_parent):
        if path.is_symlink() or not path.exists() or not path.resolve().is_relative_to(PRIVATE) or path.stat().st_mode & 0o077:
            parser.error('Private production paths required')
    if args.output_parent.resolve().is_relative_to(args.work.resolve()):
        parser.error('Assembly outputs must be separate from Fleet inputs')
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', OMP_NUM_THREADS='2', OPENBLAS_NUM_THREADS='2', MKL_NUM_THREADS='2')
    with open(PRIVATE / '.lesson-assembly-worker.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        print(json.dumps(step(args.plan, args.work, args.output_parent, retry_held=args.retry_held)), flush=True)


if __name__ == '__main__': main()
