"""Resolve one pinned ASR spelling with independently checked source chunks."""
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('scoped797', HERE / 'resolve-podcast-scoped-assembly.py')
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)
review = helper.review
RESULT = Path('/mnt/md3/spirit/bude-podcast-production/fleet-de-20261115/batches/retake-remaining-flags-01/private-reviews/scoped-797-5llr2918/results.json')
RESULT_SHA = 'e09eafce234792ff5e488e69c96a77938a00531ab19c1d67ce9db1ee273db282'
SOURCE_SHA = '38f38bd2b12ffaea2cad7eda2bae751f1a55be339f37abb6317d1e23d2dc3f23'
REPORT_SHA = '4b28991101d315939c9c5f9f5bff62cf3f6f8f5e3ff4cfe7743bdd5b93247f7e'
AUDIO_SHA = '5e58c4542039ed187d0d5d0f1c15ea8abd159e3ff3bbdef4de87ac511888f301'
IDENTITY = '1bad3e6974d607688818d7b8b653752cdd3f43048561381128c3d474a555ced2'


def insert_du(words):
    words = [dict(w) for w in words]
    tokens = [w['word'].lower().strip('.,!?') for w in words]
    positions = [i for i in range(len(tokens)-1) if tokens[i:i+2] == ['kannst', 'fragen']]
    if len(positions) != 1:
        raise ValueError('Expected exactly one missing-pronoun context')
    i = positions[0]
    words.insert(i+1, {**words[i], 'word': 'du'})
    return words


def main():
    batch = RESULT.parents[2]
    if (review.digest(RESULT) != RESULT_SHA or review.digest(batch / 'original.mp3') != SOURCE_SHA
            or review.digest(batch / 'report.json') != REPORT_SHA
            or review.digest(RESULT.parent / 'raw-recognitions.json') != '4641437c25870e0310b618c6f60719866185693196258db4cf3ad812fc6da223'):
        raise ValueError('Pinned source or review changed')
    rows = [r for r in review.read(RESULT)['results'] if r['originalInventoryIndex'] == 797]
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
        path = RESULT.parent / '00797' / f'part-{p["turn"]:04d}.wav'
        if (review.digest(path) != p['sha256'] or not review.strict_match(p['text'], p['parakeetWords'])
                or not review.strict_match(p['text'], p['whisperWords'])):
            raise ValueError('Chunk evidence failed')
    proof = row['asrProof']
    if (not helper.exact_with_variants(row['exactText'], proof['whisperWords'], {}) or
            not helper.exact_with_variants(row['exactText'], insert_du(proof['parakeetWords']), {})):
        raise ValueError('Additional word, number, negation or tail differs')
    if any(b-a > 1 for a, b in review.cleanup.quiet_intervals(review.samples(row['path']))):
        raise ValueError('Unplanned long quiet')
    resolved = {**row, 'passed': True, 'reasons': [], 'scopedEditorialDecision': {
        'originalReviewSha256': RESULT_SHA, 'audioSha256': AUDIO_SHA, 'rawRecognitionsSha256': '4641437c25870e0310b618c6f60719866185693196258db4cf3ad812fc6da223',
        'basis': 'Both recognizers match the original source chunk after the pinned wieder sichtbar spacing normalization, and Whisper matches the entire assembly; Parakeet alone omits the pronoun du in the exact kannst fragen context. Fresh unnormalized recognitions are separately hashed. Every other word, number, negation, boundary and quiet interval remains strict.',
        'humanListeningReview': False}}
    output = RESULT.with_name('scoped-797-assembly.results.json')
    review.save(output, {'sourceSha256': SOURCE_SHA, 'results': [resolved]})
    print(json.dumps({'output': str(output), 'passed': 1, 'humanListeningReview': False}))


if __name__ == '__main__':
    main()
