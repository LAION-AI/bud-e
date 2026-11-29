"""Re-review one pinned Hashverfahren spelling, preserving raw ASR."""
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('scoped993_review', HERE / 'review-fleet-podcasts.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
ROOT = Path('/mnt/md3/spirit/bude-podcast-production')
BATCH = ROOT / 'fleet-de-20261115/batches/retake-held-repeat-qa-01'
REVIEW = BATCH / 'private-reviews/review-qjb9x_i9/results.json'
INVENTORY = ROOT / 'audio-cleanup-20261115/inventory-before-fleet-adoption.json'
MANIFEST = ROOT / 'fleet-de-20261115/tasks/retake-held-repeat-qa-01/materialized.json'
MODEL = ROOT / 'audio-cleanup-20261115/parakeet-int8'
PINS = {
    REVIEW: '1e57a1d1ff31e309fa65b5b1731a2f3208a1a891e9ce3efbd588854ad858f9f5',
    BATCH / 'original.mp3': 'de80fdb3c9fb348a4d26f58d9e9075e5065e6316a96abb316eff4229d2b8ca34',
    BATCH / 'report.json': '39a0c37242fd723f944a84020781acf570f7b959b217ca5818632a962088fdce',
    BATCH / 'mapping.json': '0ed9b2f8e47f2a128fb53d14a9cdf3ee447ac1cebce71f1a939007c40e3af5b8',
    BATCH / 'episode.json': '3981af0b824c8549080ac6c33000811c355c7d4b86c7a4a2d808a009755c9231',
    REVIEW.parent / '00993/turn-0007-audit.json': '6f4afd5780f0ba3b7978596d8c04f0bceb0d2b073e770d51d5c51da5da1c7130',
    INVENTORY: '03f7ddc52f9ef7bd7762e22d9dde78474f6bca23737f3e205114aa8c5f23a7c7',
}


def normalized(words):
    result = [dict(word) for word in words]
    hits = [w for w in result if w['word'].lower().strip('.,!?') == 'haschverfahren']
    if len(hits) > 1:
        raise ValueError('Unexpected name context')
    if hits:
        hits[0]['word'] = 'Hashverfahren' + ('.' if hits[0]['word'].endswith('.') else '')
    return result


def main():
    for path, sha in PINS.items():
        if r.digest(path) != sha:
            raise ValueError('Pinned source or prior audit changed')
    original = r.read(REVIEW.parent / '00993/turn-0007-audit.json')
    if (sum(w['word'].lower().strip('.,!?') == 'haschverfahren' for w in original['whisperWords']) != 1 or
            not r.strict_match(original['text'], original['parakeetWords']) or
            not r.strict_match(original['text'], normalized(original['whisperWords']))):
        raise ValueError('Original mismatch is not exclusively the name spelling')
    original_read, original_validate, original_recognize = r.read, r.validate_batch, r.recognize
    full_mapping = original_read(BATCH / 'mapping.json')
    selected = [m for m in full_mapping if m['originalInventoryIndex'] == 993]
    if len(selected) != 1:
        raise ValueError('Expected one selected original mapping')
    raw_recognitions = []

    def read(path):
        return selected if Path(path) == BATCH / 'mapping.json' else original_read(path)

    def validate(episode, mapping, report, inventory):
        if mapping != selected:
            raise ValueError('Unexpected selected mapping')
        original_validate(episode, full_mapping, report, inventory)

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
        output = Path(tempfile.mkdtemp(prefix='scoped-993-', dir=BATCH / 'private-reviews'))
        r.read, r.validate_batch, r.recognize = read, validate, recognize
        results = r.process(BATCH, original_read(INVENTORY), original_read(MANIFEST), whisper, para, output)
        raw_file = output / 'raw-recognitions.json'
        r.save(raw_file, raw_recognitions)
        if len(results) != 1 or not results[0]['passed']:
            print(json.dumps({'output': str(output), 'passed': 0, 'humanListeningReview': False}))
            return
        row = results[0]
        row['scopedEditorialDecision'] = {'originalReviewSha256': PINS[REVIEW], 'audioSha256': row['sha256'],
            'rawRecognitionsSha256': r.digest(raw_file),
            'basis': 'Only Whisper spelling Haschverfahren is normalized to Hashverfahren in this pinned case. Both recognizers, every other word, polarity, quiet and ending remain strict. Fresh raw ASR is retained.',
            'humanListeningReview': False}
        r.save(output / 'scoped-results.json', {'sourceSha256': PINS[BATCH / 'original.mp3'], 'results': [row]})
        print(json.dumps({'output': str(output), 'passed': 1, 'humanListeningReview': False}))


if __name__ == '__main__':
    main()
