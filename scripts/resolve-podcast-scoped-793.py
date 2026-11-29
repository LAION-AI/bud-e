"""Quarantined Bias/Bayes re-review; the ambiguity requires a spelled retake."""
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('scoped793_review', HERE / 'review-fleet-podcasts.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
ROOT = Path('/mnt/md3/spirit/bude-podcast-production')
BATCH = ROOT / 'fleet-de-20261115/batches/retake-bias-repeat-01'
REVIEW = BATCH / 'private-reviews/review-wiq9fyzk/results.json'
INVENTORY = ROOT / 'audio-cleanup-20261115/inventory-before-fleet-adoption.json'
MANIFEST = ROOT / 'fleet-de-20261115/tasks/retake-bias-repeat-01/materialized.json'
MODEL = ROOT / 'audio-cleanup-20261115/parakeet-int8'
PINS = {
    REVIEW: '3909e23381422a98d6caed24da4d84b0da296c2b0d16ffd3a019c97bab6dd3e5',
    BATCH / 'original.mp3': '4d16870b5125ab7988c4e99c75629411d59de3a42d389cc286e97a0b6505a75a',
    BATCH / 'report.json': 'f5e1351a1406ef53b3f43b85ba16510304185d37dbda7190d9943136333d9544',
    BATCH / 'mapping.json': '198499b8a85d9cbaaaaea6047a493457fe2702c076f043b283e1e9b28c6d9ad0',
    BATCH / 'episode.json': 'b2c8706351f256804e5baa818178b3d852e93525578f80b6dab15e3142b2346f',
    REVIEW.parent / '00793/turn-0000-audit.json': '0b5b4aab82f84b38d197ae39333b09e9ebe0dc572018c27f6e47a2af4c51e767',
    INVENTORY: '03f7ddc52f9ef7bd7762e22d9dde78474f6bca23737f3e205114aa8c5f23a7c7',
}


def normalized(words):
    result = [dict(word) for word in words]
    hits = [w for w in result if w['word'].lower().strip('.,!?') == 'bayes']
    if len(hits) > 1:
        raise ValueError('Unexpected name context')
    if hits:
        hits[0]['word'] = 'Bias' + ('.' if hits[0]['word'].endswith('.') else '')
    return result


def main():
    raise RuntimeError('Editorially quarantined: Bias/Bayes requires an explicitly spelled recording')
    for path, sha in PINS.items():
        if r.digest(path) != sha:
            raise ValueError('Pinned source or prior audit changed')
    original = r.read(REVIEW.parent / '00793/turn-0000-audit.json')
    if (sum(w['word'].lower().strip('.,!?') == 'bayes' for w in original['whisperWords']) != 1 or
            not r.strict_match(original['text'], original['parakeetWords']) or
            not r.strict_match(original['text'], normalized(original['whisperWords']))):
        raise ValueError('Original mismatch is not exclusively the name spelling')
    original_read, original_validate, original_recognize = r.read, r.validate_batch, r.recognize
    full_mapping = original_read(BATCH / 'mapping.json')
    selected = [m for m in full_mapping if m['originalInventoryIndex'] == 793]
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
        output = Path(tempfile.mkdtemp(prefix='scoped-793-', dir=BATCH / 'private-reviews'))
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
            'basis': 'Only Whisper spelling Bayes is normalized to Bias in this pinned case. Both recognizers, every other word, polarity, quiet and ending remain strict. Fresh raw ASR is retained.',
            'humanListeningReview': False}
        r.save(output / 'scoped-results.json', {'sourceSha256': PINS[BATCH / 'original.mp3'], 'results': [row]})
        print(json.dumps({'output': str(output), 'passed': 1, 'humanListeningReview': False}))


if __name__ == '__main__':
    main()
