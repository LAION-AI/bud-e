"""Resolve one pinned ASR spelling with independently checked source chunks."""
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('scoped1044', HERE / 'resolve-podcast-scoped-assembly.py')
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)
review = helper.review
RESULT = Path('/mnt/md3/spirit/bude-podcast-production/fleet-de-20261115/batches/retake-single-revisions-02/private-reviews/review-gg1fad3_/results.json')
RESULT_SHA = '0d5b9a151cece66764b6a5720fdc45fdee5192f3d5fc41ebbf67ccb8cb6576aa'
SOURCE_SHA = '708a933b67657883700b09b5ea901d79e557d0221790a87bbd9300d5dbfa5d9d'
REPORT_SHA = '4fb5d6a45d1f054da942629978ca6fcd3826747bb928dbfbc9cf437dd491cc2c'
AUDIO_SHA = '652aa8578c6f04fc81b2fd8d69f3a6fa96876c0eeda25a6b1fb04d41220bb3ff'
IDENTITY = '62c07d18a4fdd3e59cc7db1f5e6746ab361d4f9468c56ac60303489c88270c22'


def main():
    batch = RESULT.parents[2]
    if (review.digest(RESULT) != RESULT_SHA or review.digest(batch / 'original.mp3') != SOURCE_SHA
            or review.digest(batch / 'report.json') != REPORT_SHA):
        raise ValueError('Pinned source or review changed')
    rows = [r for r in review.read(RESULT)['results'] if r['originalInventoryIndex'] == 1044]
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
        path = RESULT.parent / '01044' / f'part-{p["turn"]:04d}.wav'
        if (review.digest(path) != p['sha256'] or not review.strict_match(p['text'], p['parakeetWords'])
                or not review.strict_match(p['text'], p['whisperWords'])):
            raise ValueError('Chunk evidence failed')
    proof = row['asrProof']
    if (not helper.exact_with_variants(row['exactText'], proof['whisperWords'], {}) or
            not helper.exact_with_variants(row['exactText'], proof['parakeetWords'], {'manipationen': 'Manipulationen'})):
        raise ValueError('Additional word, number, negation or tail differs')
    if any(b-a > 1 for a, b in review.cleanup.quiet_intervals(review.samples(row['path']))):
        raise ValueError('Unplanned long quiet')
    resolved = {**row, 'passed': True, 'reasons': [], 'scopedEditorialDecision': {
        'originalReviewSha256': RESULT_SHA, 'audioSha256': AUDIO_SHA,
        'basis': 'Both recognizers match all source chunks and Whisper matches the entire assembly; only Parakeet wrote Manipationen for Manipulationen. Every other word, number, negation, boundary and quiet interval remains strict.',
        'humanListeningReview': False}}
    output = RESULT.with_name('scoped-1044.results.json')
    review.save(output, {'sourceSha256': SOURCE_SHA, 'results': [resolved]})
    print(json.dumps({'output': str(output), 'passed': 1, 'humanListeningReview': False}))


if __name__ == '__main__':
    main()
