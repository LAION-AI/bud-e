"""Re-review only the pinned Caesar/Cesar spelling, preserving raw ASR."""
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('scoped492_review', HERE / 'review-fleet-podcasts.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
ROOT = Path('/mnt/md3/spirit/bude-podcast-production')
BATCH = ROOT / 'fleet-de-20261115/batches/retake-boolean-spelling-01'
REVIEW = BATCH / 'private-reviews/review-owfdc1mk/results.json'
INVENTORY = ROOT / 'audio-cleanup-20261115/inventory-before-fleet-adoption.json'
MANIFEST = ROOT / 'fleet-de-20261115/tasks/retake-boolean-spelling-01/materialized.json'
MODEL = ROOT / 'audio-cleanup-20261115/parakeet-int8'
PINS = {
    REVIEW: '308207f4b4ac7ef4efa6d3bd8eff69537b2beb16928be5ac5314e56153a8c9a7',
    BATCH / 'original.mp3': '0fb243182c73ee4a849c83d15ac24231117f504062a1dbcbff13c0631ef218dc',
    BATCH / 'report.json': 'd7ea48ea5c5052f1b177499a103872a939e8b4606f676b2aad310c2a759cdfbc',
    BATCH / 'mapping.json': '34aacebb2216f586cd795e3cb83d4da178361c8fb9e46d16945dbfcc8d6e4a38',
    BATCH / 'episode.json': 'ca2e7d5b682a0bb679afb19dc28bea571ad0d62fcc14fcb8cbecd37fc0fe45d1',
    REVIEW.parent / '00492/turn-0002-audit.json': '728715b91a01987d643afe312dc570ea230932de8079c5aaef40f4d78690e6f8',
    INVENTORY: '03f7ddc52f9ef7bd7762e22d9dde78474f6bca23737f3e205114aa8c5f23a7c7',
}


def normalized(words):
    result = [dict(word) for word in words]
    hits = [w for i, w in enumerate(result[:-1]) if w['word'].lower().strip('.,!?') == 'wah'
            and result[i+1]['word'].lower().strip('.,!?') == 'teilbedingung']
    if len(hits) > 1:
        raise ValueError('Unexpected name context')
    if hits:
        hits[0]['word'] = 'wahre' + ('.' if hits[0]['word'].endswith('.') else '')
    return result


def main():
    for path, sha in PINS.items():
        if r.digest(path) != sha:
            raise ValueError('Pinned source or prior audit changed')
    original = r.read(REVIEW.parent / '00492/turn-0002-audit.json')
    if (sum(w['word'].lower().strip('.,!?') == 'wah' for w in original['parakeetWords']) != 1 or
            not r.strict_match(original['text'], original['whisperWords']) or
            not r.strict_match(original['text'], normalized(original['parakeetWords']))):
        raise ValueError('Original mismatch is not exclusively the name spelling')
    original_read, original_validate, original_recognize = r.read, r.validate_batch, r.recognize
    full_mapping = original_read(BATCH / 'mapping.json')
    selected = [m for m in full_mapping if m['originalInventoryIndex'] == 492]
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
        output = Path(tempfile.mkdtemp(prefix='scoped-492-', dir=BATCH / 'private-reviews'))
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
            'basis': 'Only the Parakeet adjective ending wah is normalized to wahre in this pinned case. Both recognizers, every other word, polarity, quiet and ending remain strict. Fresh raw ASR is retained.',
            'humanListeningReview': False}
        r.save(output / 'scoped-results.json', {'sourceSha256': PINS[BATCH / 'original.mp3'], 'results': [row]})
        print(json.dumps({'output': str(output), 'passed': 1, 'humanListeningReview': False}))


if __name__ == '__main__':
    main()
