"""Re-review three pinned ASR inflection/spelling variants, with raw evidence."""
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('scoped_three_review', HERE / 'review-fleet-podcasts.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
ROOT = Path('/mnt/md3/spirit/bude-podcast-production')
BATCH = ROOT / 'fleet-de-20261115/batches/retake-single-repeat-01'
REVIEW = BATCH / 'private-reviews/review-litugyoq/results.json'
INVENTORY = ROOT / 'audio-cleanup-20261115/inventory-before-fleet-adoption.json'
MANIFEST = ROOT / 'fleet-de-20261115/tasks/retake-single-repeat-01/materialized.json'
MODEL = ROOT / 'audio-cleanup-20261115/parakeet-int8'
PINS = {
    REVIEW: '365850c55b39c66bc4fd0ccec4aaf679aee8e20db90cadfa7dc49665ee748ecf',
    BATCH / 'original.mp3': '63f766dcdbd11fa4e02b3a038e599122ce82c2146225b651f7818d8f2a8f3636',
    BATCH / 'report.json': '37138be841f2cfd527d6af5bced71de19c9bbeb3e4d97991bf594072035c33fa',
    BATCH / 'mapping.json': 'ba44e1210e43148b668ec4919c04804284d6f9d7550b9cb7f099af05695b2d35',
    BATCH / 'episode.json': 'e573f844328d698339a3a4d4a04247ac373d2bc8fe3503c0e38011018e32d813',
    REVIEW.parent / '00635/turn-0001-audit.json': 'bb57ace0e39e1f0e363e1c14bfc43064120dd5940a9b48cc1079b52418558069',
    REVIEW.parent / '00781/turn-0003-audit.json': '1af3a53c8ee0191fee7e604eb11fdc6698ee5dcbd20175604e66075527f1b31b',
    REVIEW.parent / '00901/turn-0008-audit.json': '67e3651b2004c5a80ae5cb475fbdf9e54b0e2a2cb0a850cce32cb7f4d3f77d21',
    INVENTORY: '03f7ddc52f9ef7bd7762e22d9dde78474f6bca23737f3e205114aa8c5f23a7c7',
}
CASES = {635: ('parakeet', 'verschieden', 'verschiedene', 'fragen', 1),
         781: ('parakeet', 'zi', 'Ziele', 'stecken', 3),
         901: ('whisper', 'kapslung', 'Kapselung', 'macht', 8)}


def normalized(words, case):
    result = [dict(word) for word in words]
    _, before, after, following, _ = case
    tokens = [w['word'].lower().strip('.,!?') for w in result]
    hits = [i for i in range(len(tokens) - 1) if tokens[i:i+2] == [before, following]]
    if len(hits) > 1:
        raise ValueError('Repeated scoped context')
    if hits:
        result[hits[0]]['word'] = after
    return result


def main():
    for path, sha in PINS.items():
        if r.digest(path) != sha:
            raise ValueError('Pinned source or prior audit changed')
    for idx, case in CASES.items():
        model, _, _, _, turn = case
        audit = r.read(REVIEW.parent / f'{idx:05}' / f'turn-{turn:04d}-audit.json')
        other = 'whisperWords' if model == 'parakeet' else 'parakeetWords'
        selected = 'parakeetWords' if model == 'parakeet' else 'whisperWords'
        if (not r.strict_match(audit['text'], audit[other]) or
                not r.strict_match(audit['text'], normalized(audit[selected], case)) or
                r.strict_match(audit['text'], audit[selected])):
            raise ValueError('Original mismatch exceeds the specific variant')
    original_read, original_validate, original_recognize = r.read, r.validate_batch, r.recognize
    full_mapping = original_read(BATCH / 'mapping.json')
    selected = [m for m in full_mapping if m['originalInventoryIndex'] in CASES]
    if {m['originalInventoryIndex'] for m in selected} != set(CASES):
        raise ValueError('Expected three selected mappings')
    raw = []

    def read(path):
        return selected if Path(path) == BATCH / 'mapping.json' else original_read(path)

    def validate(episode, mapping, report, inventory):
        if mapping != selected:
            raise ValueError('Unexpected selection')
        original_validate(episode, full_mapping, report, inventory)

    def recognize(whisper, para, path):
        first, second, duration, windows = original_recognize(whisper, para, path)
        raw.append({'path': str(path), 'sha256': r.digest(path), 'whisperWords': first, 'parakeetWords': second})
        idx = int(Path(path).parent.name)
        case = CASES[idx]
        if case[0] == 'whisper':
            first = normalized(first, case)
        else:
            second = normalized(second, case)
        return first, second, duration, windows

    os.umask(0o077)
    with open(ROOT / '.fleet-retake-review.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for name in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
            os.environ[name] = '2'
        from faster_whisper import WhisperModel
        whisper = WhisperModel(str(r.WHISPER_SMALL), device='cpu', compute_type='int8', cpu_threads=2, local_files_only=True)
        para = r.asr.build_model(MODEL, 2)
        output = Path(tempfile.mkdtemp(prefix='scoped-three-', dir=BATCH / 'private-reviews'))
        r.read, r.validate_batch, r.recognize = read, validate, recognize
        results = r.process(BATCH, original_read(INVENTORY), original_read(MANIFEST), whisper, para, output)
        raw_file = output / 'raw-recognitions.json'
        r.save(raw_file, raw)
        passed = []
        for row in results:
            if row['passed']:
                case = CASES[row['originalInventoryIndex']]
                row['scopedEditorialDecision'] = {'originalReviewSha256': PINS[REVIEW], 'audioSha256': row['sha256'],
                    'rawRecognitionsSha256': r.digest(raw_file), 'variant': list(case[:4]),
                    'basis': 'Only this case-specific spelling or ending is normalized in its exact adjacent-word context. Both ASRs, all other words, numbers, negations, quiet and ending remain strict; raw ASR is retained.',
                    'humanListeningReview': False}
                passed.append(row)
        if passed:
            r.save(output / 'scoped-results.json', {'sourceSha256': PINS[BATCH / 'original.mp3'], 'results': passed})
        print(json.dumps({'output': str(output), 'passed': [x['originalInventoryIndex'] for x in passed], 'humanListeningReview': False}))


if __name__ == '__main__':
    main()
