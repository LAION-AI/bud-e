"""Bind a strict reassembly to its narrow, independently checked raw evidence."""
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('spelled492_review', HERE / 'review-fleet-podcasts.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
ROOT = Path('/mnt/md3/spirit/bude-podcast-production/fleet-de-20261115/batches/retake-boolean-spelling-01')
SOURCE = ROOT / 'private-reviews/scoped-492-jm60j2ya/results.json'
RAW = SOURCE.parent / 'raw-recognitions.json'
REPAIR = SOURCE.parent / 'assembly-repairs/repair-hn_7ntem/results.json'
PINS = {SOURCE: '5be227a3cde8e8e7b960b3c84816de65424ffcde3694cb8de27c529d9e98055e',
        RAW: '80fa9347754d0c5c9eb869950b11f75c70be5a251fd72e083b76f7e06d782729',
        REPAIR: '6fdb4628ba40c34ad700983b9d907e6fd853baf98c7b16ebe1b13de8b4142353',
        ROOT / 'original.mp3': '0fb243182c73ee4a849c83d15ac24231117f504062a1dbcbff13c0631ef218dc',
        ROOT / 'report.json': 'd7ea48ea5c5052f1b177499a103872a939e8b4606f676b2aad310c2a759cdfbc'}


def main():
    for path, sha in PINS.items():
        if r.digest(path) != sha:
            raise ValueError('Pinned evidence changed')
    data = r.read(REPAIR)
    rows = data['results']
    if len(rows) != 1:
        raise ValueError('Expected one reassembly')
    row = rows[0]
    if (row['originalInventoryIndex'] != 492 or not row['passed'] or row['reasons'] or
            row['sha256'] != 'f414f2473a130b80df7b161db0374d666ebdddaa4af9a197b30fea6167f83133' or
            r.digest(row['path']) != row['sha256'] or row['assemblyRepair']['originalReviewSha256'] != PINS[SOURCE]):
        raise ValueError('Reassembly changed')
    for key in ('whisperWords', 'parakeetWords'):
        words = row['asrProof'][key]
        check = r.cleanup.transcript_check(row['exactText'], words)
        if (not r.strict_match(row['exactText'], words) or not check['anchor'] or
                len(words) != check['anchor']['index'] + 1 or check['match'].get('protectedDifference')):
            raise ValueError('Strict full text, polarity, quantity or tail failed')
    if any(b-a > 1 for a, b in r.cleanup.quiet_intervals(r.samples(row['path']))):
        raise ValueError('Unplanned long quiet')
    row['scopedEditorialDecision'] = {'originalReviewSha256': PINS[SOURCE], 'audioSha256': row['sha256'],
        'rawRecognitionsPath': str(RAW), 'rawRecognitionsSha256': PINS[RAW],
        'basis': 'New explicitly spelled AND and OR recording. The raw source-turn review had only a pinned adjective-ending normalization; the repaired complete audio independently passes both recognizers without normalization, including inclusive OR, code letters, quantities and tail.',
        'humanListeningReview': False}
    output = REPAIR.with_name('spelled-492-verified.results.json')
    r.save(output, {'sourceSha256': PINS[ROOT / 'original.mp3'], 'results': [row]})
    print(json.dumps({'output': str(output), 'passed': 1, 'humanListeningReview': False}))


if __name__ == '__main__':
    main()
