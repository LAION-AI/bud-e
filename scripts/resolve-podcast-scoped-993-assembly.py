"""Resolve one pinned ASR spelling with independently checked source chunks."""
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('scoped993', HERE / 'resolve-podcast-scoped-assembly.py')
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)
review = helper.review
RESULT = Path('/mnt/md3/spirit/bude-podcast-production/fleet-de-20261115/batches/retake-held-repeat-qa-01/private-reviews/scoped-993-8oazk_7g/results.json')
RESULT_SHA = '0bb58f817930c873c9958679df9bdcd6ebd99df6efa2a766a4bb65d6756eec58'
SOURCE_SHA = 'de80fdb3c9fb348a4d26f58d9e9075e5065e6316a96abb316eff4229d2b8ca34'
REPORT_SHA = '39a0c37242fd723f944a84020781acf570f7b959b217ca5818632a962088fdce'
AUDIO_SHA = 'e304f45e9fbc07c0fa547783c295c342e5833bc57a976bc61016bb660caa0541'
IDENTITY = '4a96cb01277d5343217dcd1b2bfd6eb121d6a234d529a076aacf5a79cbcb8c8d'


def main():
    batch = RESULT.parents[2]
    if (review.digest(RESULT) != RESULT_SHA or review.digest(batch / 'original.mp3') != SOURCE_SHA
            or review.digest(batch / 'report.json') != REPORT_SHA
            or review.digest(RESULT.parent / 'raw-recognitions.json') != '49e34c5cd9ee04f1e9b98136547a9d33a8866e925b9c2f722ed21dc56ebba24a'):
        raise ValueError('Pinned source or review changed')
    rows = [r for r in review.read(RESULT)['results'] if r['originalInventoryIndex'] == 993]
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
        path = RESULT.parent / '00993' / f'part-{p["turn"]:04d}.wav'
        if (review.digest(path) != p['sha256'] or not review.strict_match(p['text'], p['parakeetWords'])
                or not review.strict_match(p['text'], p['whisperWords'])):
            raise ValueError('Chunk evidence failed')
    proof = row['asrProof']
    if (not helper.exact_with_variants(row['exactText'], proof['whisperWords'], {'salz': 'Salt', 'dateihäsch': 'Datei-Hash'}) or
            not helper.exact_with_variants(row['exactText'], proof['parakeetWords'], {})):
        raise ValueError('Additional word, number, negation or tail differs')
    if any(b-a > 1 for a, b in review.cleanup.quiet_intervals(review.samples(row['path']))):
        raise ValueError('Unplanned long quiet')
    resolved = {**row, 'passed': True, 'reasons': [], 'scopedEditorialDecision': {
        'originalReviewSha256': RESULT_SHA, 'audioSha256': AUDIO_SHA, 'rawRecognitionsSha256': '49e34c5cd9ee04f1e9b98136547a9d33a8866e925b9c2f722ed21dc56ebba24a',
        'basis': 'Both recognizers match each source chunk after the pinned Hashverfahren spelling normalization, and Parakeet matches the entire assembly; Whisper writes Salz for Salt and Dateihäsch for Datei-Hash. Salt, password-specific adjustable work and the negation remain explicit. Fresh unnormalized recognitions are separately hashed. Every other word, number, negation, boundary and quiet interval remains strict.',
        'humanListeningReview': False}}
    output = RESULT.with_name('scoped-993-assembly.results.json')
    review.save(output, {'sourceSha256': SOURCE_SHA, 'results': [resolved]})
    print(json.dumps({'output': str(output), 'passed': 1, 'humanListeningReview': False}))


if __name__ == '__main__':
    main()
