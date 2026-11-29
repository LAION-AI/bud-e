"""Check a private lesson candidate without publishing or approving it.

The candidate SHA must be supplied separately. Stored ASR and editorial claims
are not authenticated; this tool cannot prove that a fresh inference ran or that
a human listened. Successful consistency verification is not release approval.
"""
import argparse
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import re
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('candidate_live', HERE / 'diagnose-new-lesson-live-asr.py')
live = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live)
PRIVATE = live.PRIVATE


def verify(candidate_path, expected_sha, batch, fleet_work, task_id, pins, binding, selection,
           editorial, turn_review, whole_audit, model_baseline, baseline_sha, repos=live.stage.review.REPOS):
    """Rebuild provenance and artifacts; never accept stored pass as proof of ASR."""
    candidate_path, batch, fleet_work, pins, binding, selection, editorial, turn_review, whole_audit, model_baseline = map(
        Path, (candidate_path, batch, fleet_work, pins, binding, selection, editorial, turn_review, whole_audit, model_baseline))
    if (candidate_path.name != 'candidate.json' or candidate_path.is_symlink() or not candidate_path.is_file() or
            candidate_path.stat().st_mode & 0o077 or candidate_path.parent.stat().st_mode & 0o077 or
            not re.fullmatch(r'[0-9a-f]{64}', str(expected_sha)) or live.stage.digest(candidate_path) != expected_sha):
        raise ValueError('Candidate manifest missing, unsafe or changed')
    candidate = live.stage.read(candidate_path)
    if (candidate.get('schema') != 'new-lesson-private-candidate-v1' or candidate.get('diagnosticPassed') is not True or
            candidate.get('releaseApproved') is not False or candidate.get('humanListeningReview') is not False or
            candidate.get('publicFilesWritten') is not False or candidate.get('metadataApplied') is not False):
        raise ValueError('Incomplete or invalid private candidate')
    preparation = batch.parent / 'preparation.json'
    provenance = live.verify_provenance(fleet_work, task_id, preparation, selection, pins, binding, batch, repos)
    live.verify_model_baseline(model_baseline, baseline_sha)
    diagnostic = live.stage.verify_whole_audit(batch, binding, turn_review, whole_audit, selection, editorial, repos)
    mapping = live.stage.read(batch / 'mapping.json')[0]
    bound = live.stage.read(binding)
    _, timeline = live.stage.review.validate(batch, bound, repos)
    paths = list(live.stage.review.input_paths(batch, bound).values())
    pinned_order = live.stage.read(pins)
    paths += [preparation, pins, binding, selection, editorial, turn_review, whole_audit, model_baseline, candidate_path,
              *live.order_evidence_paths(fleet_work, pinned_order), fleet_work / 'tasks' / task_id / 'receipt.local.json',
              fleet_work / 'tasks' / task_id / 'materialization.local.json']
    paths += [turn_review.parent / ('turn-%04d.wav' % t['turn']) for t in timeline]
    paths += [repo / mapping[k] for repo in repos for k in ('sourceFile', 'script')]
    scope = live.registry_scope(provenance, repos)
    paths += live.registry_evidence_paths(scope, repos)
    artifacts = candidate.get('artifacts')
    if not isinstance(artifacts, dict) or len(artifacts) != 3 or 'metadata.patch' not in artifacts:
        raise ValueError('Candidate artifacts missing')
    for name, expected in artifacts.items():
        p = candidate_path.parent / name
        if (not isinstance(name, str) or Path(name).name != name or p.is_symlink() or not p.is_file() or
                p.stat().st_mode & 0o077 or not re.fullmatch(r'[0-9a-f]{64}', str(expected)) or live.stage.digest(p) != expected):
            raise ValueError('Candidate artifact changed or unsafe')
        paths.append(p)
    if {p.name for p in candidate_path.parent.iterdir()} != set(artifacts) | {'candidate.json'}:
        raise ValueError('Unexpected or incomplete candidate directory')
    before = live.checked_fingerprint(paths, (live.WHISPER, live.PARAKEET), fleet_work, pinned_order, scope)
    # Regenerate byte-for-byte in a new temporary private directory; no public I/O.
    with tempfile.TemporaryDirectory(prefix='candidate-check-', dir=candidate_path.parent.parent) as tmp:
        generated = live.write_candidate(Path(tmp) / 'candidate', batch, provenance,
                                         {'audioSha256': diagnostic['audioSha256'],
                                          'freshWholeAudioAnalysis': candidate.get('freshWholeAudioAnalysis')},
                                         baseline_sha, binding, repos)
        generated.update(segmentReviewSha256=live.stage.digest(turn_review), wholeAuditSha256=live.stage.digest(whole_audit), diagnosticPassed=True)
        if generated != candidate:
            raise ValueError('Candidate transcript, patch, metadata or provenance differs')
        for name in artifacts:
            if (Path(tmp) / 'candidate' / name).read_bytes() != (candidate_path.parent / name).read_bytes():
                raise ValueError('Candidate artifact differs from reconstructed bytes')
    if (live.verify_provenance(fleet_work, task_id, preparation, selection, pins, binding, batch, repos) != provenance or
            live.stage.verify_whole_audit(batch, binding, turn_review, whole_audit, selection, editorial, repos) != diagnostic or
            live.checked_fingerprint(paths, (live.WHISPER, live.PARAKEET), fleet_work, pinned_order, scope) != before or
            live.stage.digest(candidate_path) != expected_sha):
        raise ValueError('Evidence changed during candidate verification')
    live.verify_model_baseline(model_baseline, baseline_sha)
    return {'candidateSha256': expected_sha, 'lessonId': provenance['lessonId'], 'consistent': True,
            'releaseApproved': False, 'humanListeningReview': False,
            'limitations': 'Stored ASR provenance and reviewer identity are not authenticated; no fresh inference or human listening is proven.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('candidate', 'batch', 'fleet-work', 'pins', 'binding', 'selection', 'editorial', 'turn-review', 'whole-audit', 'model-baseline'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--candidate-sha256', required=True)
    parser.add_argument('--task-id', required=True)
    parser.add_argument('--model-baseline-sha256', required=True)
    args = parser.parse_args()
    paths = (args.candidate, args.batch, args.fleet_work, args.pins, args.binding, args.selection, args.editorial,
             args.turn_review, args.whole_audit, args.model_baseline)
    if any(not p.exists() or p.is_symlink() or not p.resolve().is_relative_to(PRIVATE.resolve()) for p in paths):
        raise ValueError('All inputs must be private production paths')
    for p in (args.pins, args.binding, args.selection, args.editorial, args.turn_review, args.whole_audit, args.model_baseline):
        if not p.is_file() or p.stat().st_mode & 0o077 or p.parent.stat().st_mode & 0o077:
            raise ValueError('Evidence files and parent directories must be private')
    with open(PRIVATE / '.fleet-retake-review.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = verify(args.candidate, args.candidate_sha256, args.batch, args.fleet_work, args.task_id,
                        args.pins, args.binding, args.selection, args.editorial, args.turn_review, args.whole_audit,
                        args.model_baseline, args.model_baseline_sha256)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__': main()
