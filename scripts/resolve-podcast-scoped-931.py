"""One immutable assembly: recover a recognizer's dropped noun, never a number."""
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('scoped931_review', HERE / 'review-fleet-podcasts.py')
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)
RESULT = Path('/mnt/md3/spirit/bude-podcast-production/fleet-de-20261115/batches/retake-held-revisions-01/private-reviews/review-bi9de41_/results.json')
RESULT_SHA = '92b7ace055c4c63ec8f5b9ba949fc8332f93b6e3921c8d516b5b898e350faa40'
SOURCE_SHA = '5bab13e4ba318182e7a0fa864375f2e42cfd10be3a58a911ca7efb4362347d03'
REPORT_SHA = 'ddcc02e05d5b2fd27b6b3e3077f193580b50b96c1d41615fb1a88a897fd0adc9'
AUDIO_SHA = 'abd7e68a3dee286c5a5f31d1863bacdfa7cb1e0af1634beca18077bc2324d3fe'
IDENTITY = '9f1650011038a9bf38940a5bd4af4476f96929805b00f734971dedb423a9a979'


def corrected_words(words):
    words = [dict(word) for word in words]
    tokens = [w['word'].lower().strip('.,!?') for w in words]
    context = ['daraus', 'entstehen', 'die', 'öffentliche', '8', 'und', '19']
    positions = [i for i in range(len(tokens)) if tokens[i:i + len(context)] == context]
    if len(positions) != 1:
        raise ValueError('Expected exact single missing-noun context')
    i = positions[0] + 3
    words[i]['word'] = 'öffentlichen'
    words.insert(i + 1, {**words[i], 'word': 'Werte'})
    return words


def main():
    if review.digest(RESULT) != RESULT_SHA:
        raise ValueError('Original review changed')
    batch = RESULT.parents[2]
    if review.digest(batch / 'original.mp3') != SOURCE_SHA or review.digest(batch / 'report.json') != REPORT_SHA:
        raise ValueError('Source or report changed')
    data = review.read(RESULT)
    rows = [r for r in data['results'] if r['originalInventoryIndex'] == 931]
    if len(rows) != 1:
        raise ValueError('Expected exactly one case')
    row = rows[0]
    if (row['passed'] or row['reasons'] != ['assembled ASR mismatch'] or row['originalIdentity'] != IDENTITY
            or row['sha256'] != AUDIO_SHA or review.digest(row['path']) != AUDIO_SHA
            or row['sourceSha256'] != SOURCE_SHA or row['reportSha256'] != REPORT_SHA):
        raise ValueError('Pinned case changed')
    parts = row['asrProof']['parts']
    if not parts or ' '.join(p['text'] for p in parts) != row['exactText']:
        raise ValueError('Chunks do not cover the exact text')
    for p in parts:
        path = RESULT.parent / '00931' / f'part-{p["turn"]:04d}.wav'
        if (review.digest(path) != p['sha256'] or not review.strict_match(p['text'], p['parakeetWords'])
                or not review.strict_match(p['text'], p['whisperWords'])):
            raise ValueError('An independently checked chunk differs')
    for words in (row['asrProof']['whisperWords'], corrected_words(row['asrProof']['parakeetWords'])):
        check = review.cleanup.transcript_check(row['exactText'], words)
        if (not review.strict_match(row['exactText'], words) or not check['anchor']
                or len(words) != check['anchor']['index'] + 1 or check['match'].get('protectedDifference')):
            raise ValueError('A further word, protected number, negation or tail differs')
    if any(b-a > 1 for a, b in review.cleanup.quiet_intervals(review.samples(row['path']))):
        raise ValueError('Unplanned long quiet remains')
    resolved = {**row, 'passed': True, 'reasons': [], 'scopedEditorialDecision': {
        'originalReviewSha256': RESULT_SHA, 'audioSha256': AUDIO_SHA,
        'basis': 'Both recognizers match every original audio chunk, Whisper matches the assembly; Parakeet alone omits Werte and its preceding inflection in the exact public-values context. All seven numbers and remaining words, polarity, tail and quiet remain strict.',
        'humanListeningReview': False}}
    output = RESULT.with_name('scoped-931.results.json')
    review.save(output, {'sourceSha256': SOURCE_SHA, 'results': [resolved]})
    print(json.dumps({'output': str(output), 'passed': 1, 'humanListeningReview': False}))


if __name__ == '__main__':
    main()
