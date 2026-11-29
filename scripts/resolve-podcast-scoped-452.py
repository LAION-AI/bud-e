"""Resolve only the documented 452 ASR spellings; never synthesize or publish."""
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('scoped_fleet_review', HERE / 'review-fleet-podcasts.py')
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)

RESULT = Path('/mnt/md3/spirit/bude-podcast-production/fleet-de-20261115/batches/retake-pronounceable-02/private-reviews/review-grlgem11/results.json')
OUTPUT = RESULT.with_name('scoped-452.results.json')
RESULT_SHA = 'acda09b7a774f82af1825510bb0015862a9178cfc067d8fc969dee6cd59a99fa'
AUDIO_SHA = '66faa628a271a218777359ecd9b10c3bfc88e37f645bc3d26b45bae19dcc87a9'
SOURCE_SHA = '5558a01350b35978f787fec5bad554b812e8b8d3309755ed75cc331204c235ec'
REPORT_SHA = '4bc4df0093dee357149d8b67ad028075488debaaeda716517cb08e33c4a858d4'


def exact_after_one_variant(text, words, before, after):
    selected = [dict(w) for w in words]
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
    original = review.read(RESULT)
    rows = [r for r in original['results'] if r['originalInventoryIndex'] == 452]
    if len(rows) != 1:
        raise ValueError('Expected exactly one original result')
    row = rows[0]
    if (row.get('passed') is not False or row.get('reasons') != ['assembled ASR mismatch'] or
            row['originalIdentity'] != '19720f7516c9f4e14d726db554514b4c89315cf044088a717b8ccaa7e37c9f5f' or
            row['sha256'] != AUDIO_SHA or review.digest(row['path']) != AUDIO_SHA or
            row['sourceSha256'] != SOURCE_SHA or row['reportSha256'] != REPORT_SHA):
        raise ValueError('Original result or exact audio no longer matches')
    batch = RESULT.parents[2]
    if review.digest(batch / 'original.mp3') != SOURCE_SHA or review.digest(batch / 'report.json') != REPORT_SHA:
        raise ValueError('Source evidence changed')
    parts = row['asrProof']['parts']
    if len(parts) != 3 or ' '.join(p['text'] for p in parts) != row['exactText']:
        raise ValueError('Replacement chunks do not cover exact approved text')
    for part in parts:
        path = RESULT.parent / '00452' / f'part-{part["turn"]:04d}.wav'
        if (review.digest(path) != part['sha256'] or
                not review.strict_match(part['text'], part['whisperWords']) or
                not review.strict_match(part['text'], part['parakeetWords'])):
            raise ValueError('Independent per-chunk evidence failed')
    proof = row['asrProof']
    if (not exact_after_one_variant(row['exactText'], proof['whisperWords'], 'stienen', 'stehen') or
            not exact_after_one_variant(row['exactText'], proof['parakeetWords'], 'großschreibungen', 'Großschreibung')):
        raise ValueError('An assembled transcript differs beyond the two exact variants')
    if any(b - a > 1 for a, b in review.cleanup.quiet_intervals(review.samples(row['path']))):
        raise ValueError('Unplanned long quiet remains')
    row = {**row, 'passed': True, 'reasons': [], 'scopedEditorialDecision': {
        'originalReviewSha256': RESULT_SHA, 'audioSha256': AUDIO_SHA,
        'variants': [{'recognizer': 'whisper', 'observed': 'stienen', 'expected': 'stehen'},
                     {'recognizer': 'parakeet', 'observed': 'Großschreibungen', 'expected': 'Großschreibung'}],
        'basis': 'Both recognizers matched each original chunk; only these two non-polarity spelling/inflection variants remain in separate assembled recognizers. All other words, negations, boundaries and quiet checks remain strict.',
        'humanListeningReview': False}}
    review.save(OUTPUT, {'sourceSha256': SOURCE_SHA, 'results': [row]})
    print(json.dumps({'output': str(OUTPUT), 'passed': 1, 'humanListeningReview': False}))


if __name__ == '__main__':
    resolve()
