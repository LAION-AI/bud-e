"""Re-review the pinned Polinom/Polynom spelling only; retain raw recognition."""
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('scoped1013_review', HERE / 'review-fleet-podcasts.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
ROOT = Path('/mnt/md3/spirit/bude-podcast-production')
BATCH = ROOT / 'fleet-de-20261115/batches/retake-technical-four-01'
REVIEW = BATCH / 'private-reviews/review-jh55ponr/results.json'
INVENTORY = ROOT / 'audio-cleanup-20261115/inventory-before-fleet-adoption.json'
MANIFEST = ROOT / 'fleet-de-20261115/tasks/retake-technical-four-01/materialized.json'
MODEL = ROOT / 'audio-cleanup-20261115/parakeet-int8'
PINS = {
    REVIEW: '887ed8eb24c5f425bf80214cf46b54e3c63ea71674302061b138722ad0f8e215',
    BATCH / 'original.mp3': 'a460cadb415941c5a8bbd210d4e7c098724b473e967787b71cb6021ea2f10f5a',
    BATCH / 'report.json': '44604a48ca2ca32173d47ac04047f637d9d44cf1660ef50f81820fc87d7b2aab',
    BATCH / 'mapping.json': 'c80c493a601edbce6bcf9868e54fad9d8853fbca67e5f403c7a91ba56228656f',
    BATCH / 'episode.json': '864071c2b0a75d57387a56fc682a29a704d436169429012801dec4cdf014c47c',
    REVIEW.parent / '01013/turn-0008-audit.json': '04c87159d69e828193184dafb2c1dd0a1c17e694f7b5aa4827a79633c6059bd1',
    INVENTORY: '03f7ddc52f9ef7bd7762e22d9dde78474f6bca23737f3e205114aa8c5f23a7c7',
}


def normalized(words):
    result = [dict(w) for w in words]
    hits = [i for i, w in enumerate(result) if w['word'] == 'Polinom']
    if len(hits) > 1:
        raise ValueError('Unexpected repeated spelling')
    if hits:
        result[hits[0]]['word'] = 'Polynom'
    return result


def main():
    for path, sha in PINS.items():
        if r.digest(path) != sha:
            raise ValueError('Pinned source or prior audit changed')
    audit = r.read(REVIEW.parent / '01013/turn-0008-audit.json')
    if (not any(w['word'] == 'Polinom' for w in audit['whisperWords']) or
            not r.strict_match(audit['text'], audit['parakeetWords']) or
            not r.strict_match(audit['text'], normalized(audit['whisperWords']))):
        raise ValueError('Prior difference is not the pinned spelling')
    orig_read, orig_validate, orig_recognize = r.read, r.validate_batch, r.recognize
    full_mapping = orig_read(BATCH / 'mapping.json')
    selected = [m for m in full_mapping if m['originalInventoryIndex'] == 1013]
    if len(selected) != 1:
        raise ValueError('Expected one mapping')
    raw = []

    def read(path):
        return selected if Path(path) == BATCH / 'mapping.json' else orig_read(path)

    def validate(episode, mapping, report, inventory):
        if mapping != selected:
            raise ValueError('Unexpected mapping')
        orig_validate(episode, full_mapping, report, inventory)

    def recognize(whisper, para, path):
        first, second, duration, windows = orig_recognize(whisper, para, path)
        raw.append({'path': str(path), 'sha256': r.digest(path), 'whisperWords': first, 'parakeetWords': second})
        return normalized(first), second, duration, windows

    os.umask(0o077)
    with open(ROOT / '.fleet-retake-review.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for name in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
            os.environ[name] = '2'
        from faster_whisper import WhisperModel
        whisper = WhisperModel(str(r.WHISPER_SMALL), device='cpu', compute_type='int8', cpu_threads=2, local_files_only=True)
        para = r.asr.build_model(MODEL, 2)
        output = Path(tempfile.mkdtemp(prefix='scoped-1013-', dir=BATCH / 'private-reviews'))
        r.read, r.validate_batch, r.recognize = read, validate, recognize
        results = r.process(BATCH, orig_read(INVENTORY), orig_read(MANIFEST), whisper, para, output)
        raw_file = output / 'raw-recognitions.json'
        r.save(raw_file, raw)
        if len(results) != 1 or not results[0]['passed']:
            print(json.dumps({'output': str(output), 'passed': 0, 'humanListeningReview': False}))
            return
        row = results[0]
        row['scopedEditorialDecision'] = {'originalReviewSha256': PINS[REVIEW], 'audioSha256': row['sha256'],
            'rawRecognitionsSha256': r.digest(raw_file), 'basis': 'Only Whisper Polinom spelling is normalized to Polynom for this pinned source. All numbers, other words, negation, tail and quiet stay strict.', 'humanListeningReview': False}
        r.save(output / 'scoped-results.json', {'sourceSha256': PINS[BATCH / 'original.mp3'], 'results': [row]})
        print(json.dumps({'output': str(output), 'passed': 1, 'humanListeningReview': False}))


if __name__ == '__main__':
    main()
