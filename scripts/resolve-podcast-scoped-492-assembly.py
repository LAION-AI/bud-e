"""Resolve one pinned ASR spelling with independently checked source chunks."""
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('scoped492', HERE / 'resolve-podcast-scoped-assembly.py')
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)
review = helper.review
RESULT = Path('/mnt/md3/spirit/bude-podcast-production/fleet-de-20261115/batches/retake-code-repeat-01/private-reviews/scoped-492-g5l2q8au/results.json')
RESULT_SHA = '77dae17f7e61c80a6deb7afb83cad92fe2e6d28bfebfd1e9a42a4e5a1ca42130'
SOURCE_SHA = '6f95beb0d73ae5b1419808f60b611ca1c4b2c6cddd7621d669f0c7d114a00eb1'
REPORT_SHA = 'ee7ccd61ae335d123115731b909f063a045384ed336d65307cb19d110a3c7c8d'
AUDIO_SHA = 'e992a5e31271f6a54ef78b67ae6c03cfe1ab60ee697aeb42a1ab33b63eb03082'
IDENTITY = 'd2eacbcff68694cc629002ddbfa2267226012917f3f1319e0a65e801e9ececf0'


def main():
    raise RuntimeError('Editorially quarantined: ODER pronunciation requires a new recording')
    batch = RESULT.parents[2]
    if (review.digest(RESULT) != RESULT_SHA or review.digest(batch / 'original.mp3') != SOURCE_SHA
            or review.digest(batch / 'report.json') != REPORT_SHA
            or review.digest(RESULT.parent / 'raw-recognitions.json') != '5790d65c3398477b88db2320d57626de03b73cee6b8d31fcd41a19595f323fbb'):
        raise ValueError('Pinned source or review changed')
    rows = [r for r in review.read(RESULT)['results'] if r['originalInventoryIndex'] == 492]
    if len(rows) != 1:
        raise ValueError('Expected one case')
    row = rows[0]
    if (row['passed'] or row['reasons'] != ['assembled ASR mismatch'] or row['originalIdentity'] != IDENTITY
            or row['sha256'] != AUDIO_SHA or review.digest(row['path']) != AUDIO_SHA
            or row['sourceSha256'] != SOURCE_SHA or row['reportSha256'] != REPORT_SHA):
        raise ValueError('Pinned case changed')
    parts = row['asrProof']['parts']
    if not parts or ' '.join(p['text'] for p in parts) != row['exactText']:
        raise ValueError('Incomplete chunk coverage')
    for p in parts:
        path = RESULT.parent / '00492' / f'part-{p["turn"]:04d}.wav'
        if (review.digest(path) != p['sha256'] or not review.strict_match(p['text'], p['parakeetWords'])
                or not review.strict_match(p['text'], p['whisperWords'])):
            raise ValueError('Chunk evidence failed')
    proof = row['asrProof']
    if (not helper.exact_with_variants(row['exactText'], proof['whisperWords'], {'udder': 'ODER'}) or
            not helper.exact_with_variants(row['exactText'], proof['parakeetWords'], {})):
        raise ValueError('Additional word, number, negation or tail differs')
    if any(b-a > 1 for a, b in review.cleanup.quiet_intervals(review.samples(row['path']))):
        raise ValueError('Unplanned long quiet')
    resolved = {**row, 'passed': True, 'reasons': [], 'scopedEditorialDecision': {
        'originalReviewSha256': RESULT_SHA, 'audioSha256': AUDIO_SHA, 'rawRecognitionsSha256': '5790d65c3398477b88db2320d57626de03b73cee6b8d31fcd41a19595f323fbb',
        'basis': 'Both recognizers match each source chunk after two pinned Parakeet spelling variants; Whisper alone writes Udder for ODER in the assembly. The UND/ODER logic, separately spelled code letters and inclusive OR remain exact. Fresh unnormalized recognitions are separately hashed. Every other word, number, negation, boundary and quiet interval remains strict.',
        'humanListeningReview': False}}
    output = RESULT.with_name('scoped-492-assembly.results.json')
    review.save(output, {'sourceSha256': SOURCE_SHA, 'results': [resolved]})
    print(json.dumps({'output': str(output), 'passed': 1, 'humanListeningReview': False}))


if __name__ == '__main__':
    main()
