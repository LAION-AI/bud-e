"""Re-review two pinned germination ASR variants, preserving raw ASR."""
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('scoped1264_review', HERE / 'review-fleet-podcasts.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
ROOT = Path('/mnt/md3/spirit/bude-podcast-production')
BATCH = ROOT / 'fleet-de-20261115/batches/retake-multiflags-revisions-02'
REVIEW = BATCH / 'private-reviews/review-ts_dt1c6/results.json'
INVENTORY = ROOT / 'audio-cleanup-20261115/inventory-before-fleet-adoption.json'
MANIFEST = ROOT / 'fleet-de-20261115/tasks/retake-multiflags-revisions-02/materialized.json'
MODEL = ROOT / 'audio-cleanup-20261115/parakeet-int8'
PINS = {
    REVIEW: '613850c1e9573fb5024a923ec1f1e73e6fd9e3620810441dd1003b7fd81d16ab',
    BATCH / 'original.mp3': '2f94662f2108e233391dce4c70e05761d79783736650fb1eefd6c9f60a4d410c',
    BATCH / 'report.json': '8bb2dd4234a20270a37f3efc6d976d68ae67aa807dc31eae623786419a170923',
    BATCH / 'mapping.json': 'a60b5c61f3cb61a65dc0dba2ef10d1c6a2a8c7eb53867f5ad0d4dbf5197f1b9b',
    BATCH / 'episode.json': 'b5efd48bc06de1a1f6fbe2d979c361a15144d779f986bade42869d89ce025407',
    REVIEW.parent / '01264/turn-0007-audit.json': '6b5b91cb3ec600229ecc860973132f2f2a2cd8b7bd30ab932605fee9927a5291',
    INVENTORY: '03f7ddc52f9ef7bd7762e22d9dde78474f6bca23737f3e205114aa8c5f23a7c7',
}


def normalized(words, replacements):
    result = [dict(word) for word in words]
    for old, new in replacements.items():
        hits = [w for w in result if w['word'].lower().strip('.,!?') == old]
        if len(hits) > 1:
            raise ValueError('Unexpected repeated variant')
        if hits:
            suffix = '.' if hits[0]['word'].endswith('.') else ''
            hits[0]['word'] = new + suffix
    return result


def main():
    for path, sha in PINS.items():
        if r.digest(path) != sha:
            raise ValueError('Pinned source or prior audit changed')
    original = r.read(REVIEW.parent / '01264/turn-0007-audit.json')
    if (sum(w['word'].lower().strip('.,!?') == 'passen' for w in original['parakeetWords']) != 1 or
            sum(w['word'].lower().strip('.,!?') == 'bonensamen' for w in original['whisperWords']) != 1 or
            not r.strict_match(original['text'], normalized(original['whisperWords'], {'bonensamen': 'Bohnensamen'})) or
            not r.strict_match(original['text'], normalized(original['parakeetWords'], {'passen': 'passende'}))):
        raise ValueError('Original mismatch exceeds the two pinned variants')
    original_read, original_validate, original_recognize = r.read, r.validate_batch, r.recognize
    full_mapping = original_read(BATCH / 'mapping.json')
    selected = [m for m in full_mapping if m['originalInventoryIndex'] == 1264]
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
        return normalized(first, {'bonensamen': 'Bohnensamen'}), normalized(second, {'passen': 'passende'}), duration, windows

    os.umask(0o077)
    with open(ROOT / '.fleet-retake-review.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for name in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
            os.environ[name] = '2'
        from faster_whisper import WhisperModel
        whisper = WhisperModel(str(r.WHISPER_SMALL), device='cpu', compute_type='int8', cpu_threads=2, local_files_only=True)
        para = r.asr.build_model(MODEL, 2)
        output = Path(tempfile.mkdtemp(prefix='scoped-1264-', dir=BATCH / 'private-reviews'))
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
            'basis': 'Only the homophone spelling Bonensamen and the adjectival ending passen are normalized in this pinned case. Water, oxygen, warmth, all other words, polarity, quiet and ending remain strict. Fresh raw ASR is retained.',
            'humanListeningReview': False}
        r.save(output / 'scoped-results.json', {'sourceSha256': PINS[BATCH / 'original.mp3'], 'results': [row]})
        print(json.dumps({'output': str(output), 'passed': 1, 'humanListeningReview': False}))


if __name__ == '__main__':
    main()
