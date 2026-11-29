"""Re-review only the pinned Caesar/Cesar spelling, preserving raw ASR."""
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('scoped903_review', HERE / 'review-fleet-podcasts.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
ROOT = Path('/mnt/md3/spirit/bude-podcast-production')
BATCH = ROOT / 'fleet-de-20261115/batches/retake-remaining-flags-01'
REVIEW = BATCH / 'private-reviews/review-kctid8ey/results.json'
INVENTORY = ROOT / 'audio-cleanup-20261115/inventory-before-fleet-adoption.json'
MANIFEST = ROOT / 'fleet-de-20261115/tasks/retake-remaining-flags-01/materialized.json'
MODEL = ROOT / 'audio-cleanup-20261115/parakeet-int8'
PINS = {
    REVIEW: '8b063eba3374ea87819e492473b522aa39e8289f89ed6713fc3e1f234c4c2076',
    BATCH / 'original.mp3': '38f38bd2b12ffaea2cad7eda2bae751f1a55be339f37abb6317d1e23d2dc3f23',
    BATCH / 'report.json': '4b28991101d315939c9c5f9f5bff62cf3f6f8f5e3ff4cfe7743bdd5b93247f7e',
    BATCH / 'mapping.json': '8741f4ce8f6b59a79ed9edda3e081fb5aa87ba2882d21a29380de9ecd708bfcd',
    BATCH / 'episode.json': 'dded1a6ddde4123bf9537c4cafb81a2bffcf8fc86b60618bafc84d69e44eb1fd',
    REVIEW.parent / '00903/turn-0012-audit.json': '493dc0930bb20bf84055d7a540e2bdd57babf16c5ceb226a47ac4f5319806a53',
    INVENTORY: '03f7ddc52f9ef7bd7762e22d9dde78474f6bca23737f3e205114aa8c5f23a7c7',
}


def normalized(words):
    result = [dict(word) for word in words]
    hits = [w for w in result if w['word'].startswith('Cesar')]
    if len(hits) > 1 or any(w['word'] not in ('Cesar', 'Cesar-Verschlüsselung') for w in hits):
        raise ValueError('Unexpected name context')
    if hits:
        hits[0]['word'] = hits[0]['word'].replace('Cesar', 'Caesar', 1)
    return result


def main():
    for path, sha in PINS.items():
        if r.digest(path) != sha:
            raise ValueError('Pinned source or prior audit changed')
    original = r.read(REVIEW.parent / '00903/turn-0012-audit.json')
    if (sum(w['word'].startswith('Cesar') for w in original['parakeetWords']) != 1 or
            not r.strict_match(original['text'], original['whisperWords']) or
            not r.strict_match(original['text'], normalized(original['parakeetWords']))):
        raise ValueError('Original mismatch is not exclusively the name spelling')
    original_read, original_validate, original_recognize = r.read, r.validate_batch, r.recognize
    full_mapping = original_read(BATCH / 'mapping.json')
    selected = [m for m in full_mapping if m['originalInventoryIndex'] == 903]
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
        return first, normalized(second), duration, windows

    os.umask(0o077)
    with open(ROOT / '.fleet-retake-review.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for name in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
            os.environ[name] = '2'
        from faster_whisper import WhisperModel
        whisper = WhisperModel(str(r.WHISPER_SMALL), device='cpu', compute_type='int8', cpu_threads=2, local_files_only=True)
        para = r.asr.build_model(MODEL, 2)
        output = Path(tempfile.mkdtemp(prefix='scoped-903-', dir=BATCH / 'private-reviews'))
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
            'basis': 'Only Parakeet spelling Cesar is normalized to Caesar in this pinned case. Both recognizers, shift three, A to D, wrap from Z to A, all other words, polarity, quiet and ending remain strict. Fresh raw ASR is retained.',
            'humanListeningReview': False}
        r.save(output / 'scoped-results.json', {'sourceSha256': PINS[BATCH / 'original.mp3'], 'results': [row]})
        print(json.dumps({'output': str(output), 'passed': 1, 'humanListeningReview': False}))


if __name__ == '__main__':
    main()
