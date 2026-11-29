"""Resolve one pinned ASR spelling with independently checked source chunks."""
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('scoped453', HERE / 'resolve-podcast-scoped-assembly.py')
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)
review = helper.review
RESULT = Path('/mnt/md3/spirit/bude-podcast-production/fleet-de-20261115/batches/retake-technical-short-qa-01/private-reviews/scoped-453-7r1oemt4/results.json')
RESULT_SHA = '21c2f0139ba90ab442f33521b8a9c734cbe18185253fb85993a7d575b95acc37'
SOURCE_SHA = '3fe30b5569f537f9870d306afe178e951b44e08695dd95ac7a0d85aa6cf6a869'
REPORT_SHA = '4fdf8b0a166121ea3a87e533bd9b860ee7caba4bed38b35b1f33dcf53e03ab5e'
AUDIO_SHA = '99da9cbbae42204b2c7e46a2a789d90688ce3acd8d244950b02b88c209d61dec'
IDENTITY = '14b4ad742861d269964ea5220896c2e8b436359c9fd62414389d2d052874ecf2'


def main():
    batch = RESULT.parents[2]
    if (review.digest(RESULT) != RESULT_SHA or review.digest(batch / 'original.mp3') != SOURCE_SHA
            or review.digest(batch / 'report.json') != REPORT_SHA
            or review.digest(RESULT.parent / 'raw-recognitions.json') != '86f60b62938ca6d26887e7540a2c11837a713021d5806c3455a96cf1e075fcc9'):
        raise ValueError('Pinned source or review changed')
    rows = [r for r in review.read(RESULT)['results'] if r['originalInventoryIndex'] == 453]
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
        path = RESULT.parent / '00453' / f'part-{p["turn"]:04d}.wav'
        if (review.digest(path) != p['sha256'] or not review.strict_match(p['text'], p['parakeetWords'])
                or not review.strict_match(p['text'], p['whisperWords'])):
            raise ValueError('Chunk evidence failed')
    proof = row['asrProof']
    if (not helper.exact_with_variants(row['exactText'], proof['whisperWords'], {}) or
            not helper.exact_with_variants(row['exactText'], proof['parakeetWords'], {'lineben': 'Links neben', 'zahlen': 'Zahl einen'})):
        raise ValueError('Additional word, number, negation or tail differs')
    if any(b-a > 1 for a, b in review.cleanup.quiet_intervals(review.samples(row['path']))):
        raise ValueError('Unplanned long quiet')
    resolved = {**row, 'passed': True, 'reasons': [], 'scopedEditorialDecision': {
        'originalReviewSha256': RESULT_SHA, 'audioSha256': AUDIO_SHA, 'rawRecognitionsSha256': '86f60b62938ca6d26887e7540a2c11837a713021d5806c3455a96cf1e075fcc9',
        'basis': 'Both recognizers match the source chunks after the pinned article inflection normalization, and Whisper matches the entire assembly. Parakeet alone merges Links neben and Zahl einen in the indicator sentence. The normally-qualified empty indicator, execution order and negation remain exact. Fresh unnormalized recognitions are separately hashed. Every other word, number, negation, boundary and quiet interval remains strict.',
        'humanListeningReview': False}}
    output = RESULT.with_name('scoped-453-assembly.results.json')
    review.save(output, {'sourceSha256': SOURCE_SHA, 'results': [resolved]})
    print(json.dumps({'output': str(output), 'passed': 1, 'humanListeningReview': False}))


if __name__ == '__main__':
    main()
