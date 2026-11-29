"""Resolve one pinned ASR spelling with independently checked source chunks."""
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('scoped903', HERE / 'resolve-podcast-scoped-assembly.py')
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)
review = helper.review
RESULT = Path('/mnt/md3/spirit/bude-podcast-production/fleet-de-20261115/batches/retake-remaining-flags-01/private-reviews/scoped-903-texq32hk/results.json')
RESULT_SHA = '71e4500b8283f609b73050222dc19da490e60b585361de9699faab06a92989b5'
SOURCE_SHA = '38f38bd2b12ffaea2cad7eda2bae751f1a55be339f37abb6317d1e23d2dc3f23'
REPORT_SHA = '4b28991101d315939c9c5f9f5bff62cf3f6f8f5e3ff4cfe7743bdd5b93247f7e'
AUDIO_SHA = 'ea220fe740fb9d69d3f7c8c81684a99144c94e1187e74385014817f8794a5952'
IDENTITY = 'dfdcf2e8dfe88fe8374e0d200b8fc3d0c100a00a5291059dfa75972e36fbb959'


def main():
    batch = RESULT.parents[2]
    if (review.digest(RESULT) != RESULT_SHA or review.digest(batch / 'original.mp3') != SOURCE_SHA
            or review.digest(batch / 'report.json') != REPORT_SHA
            or review.digest(RESULT.parent / 'raw-recognitions.json') != '8758112d4ce21ab86b2f7e7afdcaef720ca0a42a15db899a869b7ffe468941cf'):
        raise ValueError('Pinned source or review changed')
    rows = [r for r in review.read(RESULT)['results'] if r['originalInventoryIndex'] == 903]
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
        path = RESULT.parent / '00903' / f'part-{p["turn"]:04d}.wav'
        if (review.digest(path) != p['sha256'] or not review.strict_match(p['text'], p['parakeetWords'])
                or not review.strict_match(p['text'], p['whisperWords'])):
            raise ValueError('Chunk evidence failed')
    proof = row['asrProof']
    if (not helper.exact_with_variants(row['exactText'], proof['whisperWords'], {}) or
            not helper.exact_with_variants(row['exactText'], proof['parakeetWords'], {'beginn': 'beginnt'})):
        raise ValueError('Additional word, number, negation or tail differs')
    if any(b-a > 1 for a, b in review.cleanup.quiet_intervals(review.samples(row['path']))):
        raise ValueError('Unplanned long quiet')
    resolved = {**row, 'passed': True, 'reasons': [], 'scopedEditorialDecision': {
        'originalReviewSha256': RESULT_SHA, 'audioSha256': AUDIO_SHA, 'rawRecognitionsSha256': '8758112d4ce21ab86b2f7e7afdcaef720ca0a42a15db899a869b7ffe468941cf',
        'basis': 'Both recognizers match each separately checked source chunk after the pinned Cesar/Caesar spelling normalization, and Whisper matches the entire assembly; Parakeet alone drops the final consonant in beginnt. The number three and letters A, D and Z remain exact. Fresh unnormalized recognitions are separately hashed. Every other word, number, negation, boundary and quiet interval remains strict.',
        'humanListeningReview': False}}
    output = RESULT.with_name('scoped-903-assembly.results.json')
    review.save(output, {'sourceSha256': SOURCE_SHA, 'results': [resolved]})
    print(json.dumps({'output': str(output), 'passed': 1, 'humanListeningReview': False}))


if __name__ == '__main__':
    main()
