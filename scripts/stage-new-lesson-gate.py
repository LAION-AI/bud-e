"""Reserved fail-closed staging contract for future new lesson podcasts.

This module intentionally cannot approve, stage, publish, or write a patch.
The per-turn reviewer is not a whole-audio review: a versioned, independently
verifiable full-audio dual-ASR/tail and pause audit has not been integrated.
An arbitrary JSON claiming it passed is not evidence. Do not turn this guard
into a boolean override; first implement and test real evidence verification.
"""
import hashlib
import importlib.util
import json
import math
import numbers
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('new_lesson_review_gate', HERE / 'review-new-lesson-fleet.py')
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)
spec = importlib.util.spec_from_file_location('whole_audio_verifier', HERE / 'audit-new-lesson-whole-audio.py')
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)
spec = importlib.util.spec_from_file_location('editorial_review_verifier', HERE / 'validate-podcast-editorial-review.py')
editorial = importlib.util.module_from_spec(spec)
spec.loader.exec_module(editorial)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def check_turn_evidence(batch, binding, result_path, repos=review.REPOS):
    """Check structural/hash-bound turn evidence, not a release approval."""
    batch, result_path = Path(batch), Path(result_path)
    result = read(result_path)
    if (result.get('schema') != 'new-lesson-segment-review-v1' or
            result.get('passed') is not False or result.get('segmentAsrPassed') is not True):
        raise ValueError('Turn review does not bind current inputs')
    _, timeline, inputs, _ = audit.check_segment(batch, binding, result_path, repos)
    return {'turns': len(timeline), 'audioSha256': inputs['original.mp3'], 'reviewSha256': digest(result_path),
            'episodeSha256': inputs['episode.json'], 'mappingSha256': inputs['mapping.json']}


def check_complete_audio_and_pauses(turn_evidence, full_audio_artifact):
    """Always reject until a real full-audio proof verifier exists.

    Required future contract: independently produced whole-audio Whisper and
    Parakeet raw transcripts; exact words/numbers/negations and both tails;
    measured pauses against the intended timeline; hashes binding audio,
    episode, mapping, source, script, ASR model versions and review artifacts.
    A passed flag or reviewer assertion is explicitly insufficient.
    """
    raise ValueError('Full-audio dual-ASR/tail and pause evidence verifier not integrated')


def verify_whole_audit(batch, binding_path, turn_review_path, whole_audit_path, selection_path, editorial_path, repos=review.REPOS):
    """Recheck saved diagnostics against actual bytes; never approve release.

    Stored ASR output is unauthenticated and is not independently regenerated.
    This is a consistency diagnostic, not proof that the recognizers ran.
    """
    batch, binding_path, turn_review_path, whole_audit_path = map(Path, (batch, binding_path, turn_review_path, whole_audit_path))
    originals = [binding_path, turn_review_path, whole_audit_path, Path(selection_path), Path(editorial_path)]
    before = [digest(p) for p in originals]
    binding = read(binding_path)
    episode, timeline, inputs, clip_hashes = audit.check_segment(batch, binding, turn_review_path, repos)
    proof = read(whole_audit_path)
    mapping = read(batch / 'mapping.json')[0]
    selected = editorial.verify_files(selection_path, editorial_path, repos)
    selection = read(selection_path)
    choices = [x for x in selection.get('paths', []) if isinstance(x, dict) and x.get('id') == selected['id']]
    if (len(choices) != 1 or Path(choices[0].get('reviewArtifact', '')).resolve() != Path(editorial_path).resolve() or
            choices[0].get('reviewArtifactSha256') != before[4] or choices[0].get('reviewerId', '').strip() != selected['reviewerId'] or
            Path(editorial_path).is_symlink() or Path(editorial_path).stat().st_mode & 0o077 or
            Path(editorial_path).parent.stat().st_mode & 0o077 or
            any(Path(editorial_path).resolve().is_relative_to(p.resolve()) for p in (*repos, editorial.prepare.PUBLIC))):
        raise ValueError('Editorial artifact is not the selected private review')
    if (selected['sourceSha256'] != mapping['sourceSha256'] or selected['scriptSha256'] != mapping['scriptSha256'] or
            selected['id'] != '/'.join((mapping['subject'], mapping['module'], mapping['key']))):
        raise ValueError('Editorial review does not bind this lesson')
    if (proof.get('schema') != 'new-lesson-whole-audio-v1' or proof.get('diagnosticPassed') is not True or
            proof.get('releaseApproved') is not False or proof.get('inputs') != inputs or
            proof.get('segmentReviewSha256') != before[1] or proof.get('bindingSha256') != before[0] or
            proof.get('clipSha256') != clip_hashes or proof.get('sourceSha256') != mapping['sourceSha256'] or
            proof.get('scriptSha256') != mapping['scriptSha256'] or proof.get('quietThresholdDb') != -42 or
            proof.get('whisperRevision') != '536b0662742c02347bc0e980a01041f333bce120' or
            proof.get('parakeetRevision') != audit.fleet.asr.MODEL_REVISION):
        raise ValueError('Whole-audio audit binding or model provenance mismatch')
    # The clip hash must correspond to an actual slice of the pinned audio,
    # rather than merely matching another arbitrary file in the review folder.
    with tempfile.TemporaryDirectory(prefix='lesson-audit-') as temp:
        for item, expected in zip(timeline, clip_hashes):
            clip = Path(temp) / 'turn.wav'
            audit.fleet.command(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1', '-ss', str(item['start_s']),
                                 '-t', str(item['end_s'] - item['start_s']), '-i', str(batch / 'original.mp3'),
                                 '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', '-y', str(clip)])
            if digest(clip) != expected:
                raise ValueError('Clip is not the pinned source audio slice')
    samples = audit.fleet.samples(batch / 'original.mp3')
    duration = len(samples) / 16000
    quiet = audit.fleet.cleanup.quiet_intervals(samples, minimum=.01)
    if proof.get('duration') != duration or proof.get('quietIntervals') != [list(x) for x in quiet]:
        raise ValueError('PCM duration or quiet intervals differ from stored audit')
    for key in ('whisperWords', 'parakeetWords'):
        words = proof.get(key)
        if not isinstance(words, list):
            raise ValueError('Missing timestamped ASR words')
        previous_end = 0.0
        for word in words:
            if (not isinstance(word, dict) or any(isinstance(word.get(k),bool) or not isinstance(word.get(k),numbers.Real) or
                    not math.isfinite(word.get(k)) for k in ('start','end')) or word['start'] < previous_end):
                raise ValueError('Overlapping or invalid ASR timestamps')
            previous_end = word['end']
    result = audit.evaluate(episode, timeline, duration, quiet, proof.get('whisperWords'), proof.get('parakeetWords'))
    if proof.get('analysis') != result:
        raise ValueError('Stored whole-audio analysis differs from recomputation')
    _, _, after_inputs, after_clips = audit.check_segment(batch, binding, turn_review_path, repos)
    if inputs != after_inputs or clip_hashes != after_clips or before != [digest(p) for p in originals]:
        raise ValueError('Evidence changed during verification')
    return {'diagnosticConsistent': True, 'releaseApproved': False, 'audioSha256': inputs['original.mp3'],
            'wholeAuditSha256': before[2], 'reviewArtifactSha256': before[4],
            'limitations': 'Stored ASR and editorial identity are not authenticated; no release authorization.'}


def evaluate(batch, binding, turn_review, full_audio_artifact, repos=review.REPOS):
    evidence = check_turn_evidence(batch, binding, turn_review, repos)
    check_complete_audio_and_pauses(evidence, full_audio_artifact)
    raise ValueError('Independent content approval verifier not integrated')


if __name__ == '__main__':
    raise SystemExit('Disabled: no verified whole-audio and pause evidence integration; no output written.')
