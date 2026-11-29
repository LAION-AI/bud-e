"""Resolve two specifically pinned, independently checked ASR spellings only."""
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('scoped_assembly_review', HERE / 'review-fleet-podcasts.py')
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)

RESULT = Path('/mnt/md3/spirit/bude-podcast-production/fleet-de-20261115/batches/retake-single-flags-02/private-reviews/review-yqt6fwth/results.json')
OUTPUT = RESULT.with_name('scoped-assembly.results.json')
RESULT_SHA = '860e86d484f65db9d1b7566ba958bf917b79a8f9f2da7076dfaf651f1d75018f'
SOURCE_SHA = '632c12767d4365ae8a91adb635ed38e554aa009ebede524325cf2a905e77ca8e'
REPORT_SHA = '84ee4a1b76a5254f394bf6b32240de5203bcf50c2b6648895223e80049064837'
CASES = {
    1023: {'identity': 'be25e76d59aac1208052a17a31a92941914d764e56770fbd8eacd034ca7a3931',
           'sha': '6ac191f47f8d25bcb36d549a93aa441eb34fd51b5cd9cb44ee5327e14ab2b5fb',
           'reasons': ['assembled ASR mismatch', 'assembled audio has unverified tail'],
           'whisper': {}, 'parakeet': {'thor': 'Tor', 'weitgeleitet': 'weitergeleitet'}},
    1261: {'identity': 'cef677227b499badcd9a657453b25ac6aa45fa83b908ff6174961414ed3f295a',
           'sha': 'f618ab73398282e8c6dc78d35415d65993f1f464bd34bf041a1c5b8ad75ef691',
           'reasons': ['assembled ASR mismatch'],
           'whisper': {'liebensfreundlicher': 'lebensfreundlicher'}, 'parakeet': {}}
}


def exact_with_variants(text, words, variants):
    selected = [dict(w) for w in words]
    for before, after in variants.items():
        hits = [w for w in selected if w['word'].lower().strip('.,!?') == before]
        if len(hits) != 1:
            return False
        hits[0]['word'] = after
    check = review.cleanup.transcript_check(text, selected)
    return bool(review.strict_match(text, selected) and check['anchor'] and
                len(selected) == check['anchor']['index'] + 1 and
                not check['match'].get('protectedDifference'))


def resolve():
    if review.digest(RESULT) != RESULT_SHA:
        raise ValueError('Pinned original review changed')
    data = review.read(RESULT)
    batch = RESULT.parents[2]
    if review.digest(batch / 'original.mp3') != SOURCE_SHA or review.digest(batch / 'report.json') != REPORT_SHA:
        raise ValueError('Original audio or report changed')
    resolved = []
    for idx, case in CASES.items():
        matches = [r for r in data['results'] if r['originalInventoryIndex'] == idx]
        if len(matches) != 1:
            raise ValueError('Expected exactly one result per case')
        row = matches[0]
        if (row.get('passed') is not False or row.get('reasons') != case['reasons'] or
                row['originalIdentity'] != case['identity'] or row['sha256'] != case['sha'] or
                review.digest(row['path']) != case['sha'] or row['sourceSha256'] != SOURCE_SHA or
                row['reportSha256'] != REPORT_SHA):
            raise ValueError('Result no longer matches the exact reviewed case')
        parts = row['asrProof']['parts']
        if not parts or ' '.join(p['text'] for p in parts) != row['exactText']:
            raise ValueError('Chunk texts do not cover the expected text')
        for p in parts:
            path = RESULT.parent / f'{idx:05d}' / f'part-{p["turn"]:04d}.wav'
            if (review.digest(path) != p['sha256'] or not review.strict_match(p['text'], p['whisperWords']) or
                    not review.strict_match(p['text'], p['parakeetWords'])):
                raise ValueError('Independent chunk evidence failed')
        proof = row['asrProof']
        if (not exact_with_variants(row['exactText'], proof['whisperWords'], case['whisper']) or
                not exact_with_variants(row['exactText'], proof['parakeetWords'], case['parakeet'])):
            raise ValueError('More than the pinned assembled variants differs')
        if any(b-a > 1 for a, b in review.cleanup.quiet_intervals(review.samples(row['path']))):
            raise ValueError('Unplanned long quiet remains')
        resolved.append({**row, 'passed': True, 'reasons': [], 'scopedEditorialDecision': {
            'originalReviewSha256': RESULT_SHA, 'audioSha256': case['sha'],
            'whisperVariants': case['whisper'], 'parakeetVariants': case['parakeet'],
            'basis': 'Both recognizers passed each original chunk. Only the listed assembled spelling/inflection variants are resolved; all other words, polarity, numerals, boundaries and quiet remain strict.',
            'humanListeningReview': False}})
    review.save(OUTPUT, {'sourceSha256': SOURCE_SHA, 'results': resolved})
    print(json.dumps({'output': str(OUTPUT), 'passed': len(resolved), 'humanListeningReview': False}))


if __name__ == '__main__':
    resolve()
