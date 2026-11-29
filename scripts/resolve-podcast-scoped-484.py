"""Re-review one pinned Lehrzeichen/Leerzeichen ASR homophone, with raw evidence."""
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('scoped484_review', HERE / 'review-fleet-podcasts.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
ROOT = Path('/mnt/md3/spirit/bude-podcast-production')
BATCH = ROOT / 'fleet-de-20261115/batches/retake-indentation-01'
REVIEW = BATCH / 'private-reviews/review-h7bn_a6j/results.json'
INVENTORY = ROOT / 'audio-cleanup-20261115/inventory-before-fleet-adoption.json'
MANIFEST = ROOT / 'fleet-de-20261115/tasks/retake-indentation-01/materialized.json'
MODEL = ROOT / 'audio-cleanup-20261115/parakeet-int8'
PINS = {
    REVIEW: 'd73bbb8250512ce59ebab0e259ad7ff25f35a32bdbdda0ce691a53fd1b870e94',
    BATCH / 'original.mp3': '8e62a3472815ac698a64ea69877ffdf35f9578b38d9c193dfcac0d05c2416b5f',
    BATCH / 'report.json': 'c5e4541da7668f726816a084f2ac7c359b101facea32bf17b60cbee113de8d0d',
    REVIEW.parent / '00484/turn-0000-audit.json': '9cbc119d8d10d03c003336c5c65ab8d4a497d6fe60c1cad85ccf401d19c53e93',
    INVENTORY: '03f7ddc52f9ef7bd7762e22d9dde78474f6bca23737f3e205114aa8c5f23a7c7',
}


def normalized(words):
    result = [dict(word) for word in words]
    hits = [w for w in result if w['word'].lower().strip('.,!?') == 'lehrzeichen']
    if len(hits) > 1:
        raise ValueError('Unexpected repeated homophone')
    if hits:
        hits[0]['word'] = 'Leerzeichen' + ('.' if hits[0]['word'].endswith('.') else '')
    return result


def check_pins(pins):
    for path, sha in pins.items():
        if r.digest(path) != sha:
            raise ValueError('Pinned source or prior audit changed')


def main():
    check_pins(PINS)
    rows = r.read(REVIEW)['results']
    if len(rows) != 1 or rows[0]['originalInventoryIndex'] != 484 or rows[0]['reasons'] != ['turn 0: independent ASR mismatch']:
        raise ValueError('Unexpected original review')
    original = r.read(REVIEW.parent / '00484/turn-0000-audit.json')
    if (sum(w['word'].lower().strip('.,!?') == 'lehrzeichen' for w in original['whisperWords']) != 1 or
            not r.strict_match(original['text'], original['parakeetWords']) or
            not r.strict_match(original['text'], normalized(original['whisperWords']))):
        raise ValueError('Original mismatch is not exclusively the pinned homophone')
    original_recognize = r.recognize
    raw_recognitions = []

    def recognize(whisper, para, path):
        first, second, duration, windows = original_recognize(whisper, para, path)
        raw_recognitions.append({'path': str(path), 'sha256': r.digest(path), 'whisperWords': first,
                                 'parakeetWords': second})
        return normalized(first), second, duration, windows

    os.umask(0o077)
    with open(ROOT / '.fleet-retake-review.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for name in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
            os.environ[name] = '2'
        from faster_whisper import WhisperModel
        whisper = WhisperModel(str(r.WHISPER_SMALL), device='cpu', compute_type='int8', cpu_threads=2, local_files_only=True)
        para = r.asr.build_model(MODEL, 2)
        output = Path(tempfile.mkdtemp(prefix='scoped-484-', dir=BATCH / 'private-reviews'))
        r.recognize = recognize
        results = r.process(BATCH, r.read(INVENTORY), r.read(MANIFEST), whisper, para, output)
        raw_file = output / 'raw-recognitions.json'
        r.save(raw_file, raw_recognitions)
        if len(results) != 1 or not results[0]['passed']:
            print(json.dumps({'output': str(output), 'passed': 0, 'humanListeningReview': False}))
            return
        row = results[0]
        row['scopedEditorialDecision'] = {'originalReviewSha256': PINS[REVIEW],
            'audioSha256': row['sha256'], 'rawRecognitionsSha256': r.digest(raw_file),
            'basis': 'Only Whisper spelling Lehrzeichen is normalized to the homophone Leerzeichen in this one pinned recording. Both ASRs, all remaining words, four spaces, negation, quiet and final tail remain strict; original and fresh raw recognitions are preserved.',
            'humanListeningReview': False}
        r.save(output / 'scoped-results.json', {'sourceSha256': PINS[BATCH / 'original.mp3'], 'results': [row]})
        print(json.dumps({'output': str(output), 'passed': 1, 'humanListeningReview': False}))


if __name__ == '__main__':
    main()
