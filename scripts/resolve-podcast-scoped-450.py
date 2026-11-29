"""Re-review only the pinned missing pronoun beside decimal 1.5, preserving raw ASR."""
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('scoped450_review', HERE / 'review-fleet-podcasts.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
ROOT = Path('/mnt/md3/spirit/bude-podcast-production')
BATCH = ROOT / 'fleet-de-20261115/batches/retake-niche-repeat-02'
REVIEW = BATCH / 'private-reviews/review-51f6tvlj/results.json'
INVENTORY = ROOT / 'audio-cleanup-20261115/inventory-before-fleet-adoption.json'
MANIFEST = ROOT / 'fleet-de-20261115/tasks/retake-niche-repeat-02/materialized.json'
MODEL = ROOT / 'audio-cleanup-20261115/parakeet-int8'
PINS = {
    REVIEW: '8ccfc48a86ce2b57216a196e6594b109219030967c5567dcf4c3607e1508ce8d',
    BATCH / 'original.mp3': '9c7a321079ccf8ebdffb1b24bf8ed00a1f255c14c37090f2c243fa84481a0833',
    BATCH / 'report.json': 'fb3ceed5a8a43a584a7ccb569f856e2e15c4272e4c4e8053374fb70f3584f047',
    BATCH / 'mapping.json': 'd98f7bf57da069fa19c286eda390715455d2fa5aab036e0468722d49e01d5fb2',
    BATCH / 'episode.json': 'a26fdc0c5962c537515336f03c68ffa5c425fea0190217762af686ee1d618e77',
    REVIEW.parent / '00450/turn-0001-audit.json': 'd6e094375ec85aa6a7b8c289b60689b27ae625792ab0c979a4ed2da85e981f53',
    INVENTORY: '03f7ddc52f9ef7bd7762e22d9dde78474f6bca23737f3e205114aa8c5f23a7c7',
}


def normalized(words):
    result = [dict(word) for word in words]
    numeric = [i for i, w in enumerate(result) if w['word'] == '1.5' or
               (w['word'] == '1' and i + 1 < len(result) and result[i+1]['word'] == '.5')]
    if len(numeric) > 1:
        raise ValueError('Unexpected repeated decimal')
    if numeric:
        i = numeric[0]
        if result[i]['word'] == '1':
            del result[i+1]
        result[i]['word'] = 'eins Punkt fünf'
        if i and result[i-1]['word'].lower() == 'schreibst':
            result.insert(i, {**result[i-1], 'word': 'du'})
    return result


def main():
    for path, sha in PINS.items():
        if r.digest(path) != sha:
            raise ValueError('Pinned source or prior audit changed')
    original = r.read(REVIEW.parent / '00450/turn-0001-audit.json')
    if (sum(w['word'] == '1.5' for w in original['parakeetWords']) != 1 or
            not r.strict_match(original['text'], normalized(original['whisperWords'])) or
            not r.strict_match(original['text'], normalized(original['parakeetWords']))):
        raise ValueError('Original mismatch is not exclusively the name spelling')
    original_read, original_validate, original_recognize = r.read, r.validate_batch, r.recognize
    full_mapping = original_read(BATCH / 'mapping.json')
    selected = [m for m in full_mapping if m['originalInventoryIndex'] == 450]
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
        return normalized(first), normalized(second), duration, windows

    os.umask(0o077)
    with open(ROOT / '.fleet-retake-review.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for name in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
            os.environ[name] = '2'
        from faster_whisper import WhisperModel
        whisper = WhisperModel(str(r.WHISPER_SMALL), device='cpu', compute_type='int8', cpu_threads=2, local_files_only=True)
        para = r.asr.build_model(MODEL, 2)
        output = Path(tempfile.mkdtemp(prefix='scoped-450-', dir=BATCH / 'private-reviews'))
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
            'basis': 'Only the exact decimal representation 1.5 (including its split-token form) is rendered as spoken eins Punkt fünf, and the missing pronoun du immediately before it is restored. Both recognizers, the separately spoken point versus comma, negation, all other words, quiet and ending remain strict. Fresh raw ASR is retained.',
            'humanListeningReview': False}
        r.save(output / 'scoped-results.json', {'sourceSha256': PINS[BATCH / 'original.mp3'], 'results': [row]})
        print(json.dumps({'output': str(output), 'passed': 1, 'humanListeningReview': False}))


if __name__ == '__main__':
    main()
