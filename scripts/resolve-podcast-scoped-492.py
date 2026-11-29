"""Re-review two pinned germination ASR variants, preserving raw ASR."""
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
BATCH = ROOT / 'fleet-de-20261115/batches/retake-code-repeat-01'
REVIEW = BATCH / 'private-reviews/review-ur8yk3y6/results.json'
INVENTORY = ROOT / 'audio-cleanup-20261115/inventory-before-fleet-adoption.json'
MANIFEST = ROOT / 'fleet-de-20261115/tasks/retake-code-repeat-01/materialized.json'
MODEL = ROOT / 'audio-cleanup-20261115/parakeet-int8'
PINS = {
    REVIEW: '29faae3373b31cb811ca5a028a169e18d33ed6cbc6ee948d05ce20a2ef889909',
    BATCH / 'original.mp3': '6f95beb0d73ae5b1419808f60b611ca1c4b2c6cddd7621d669f0c7d114a00eb1',
    BATCH / 'report.json': 'ee7ccd61ae335d123115731b909f063a045384ed336d65307cb19d110a3c7c8d',
    BATCH / 'mapping.json': '46a683644afcd434981f61fe726c47242551f9451b7b9c6ce331fddc1af7b05e',
    BATCH / 'episode.json': 'ee9c3a0d554faba9b93fceeff1208bb2c9e1ce4f9621f6195594adda0e30f2aa',
    REVIEW.parent / '00492/turn-0000-audit.json': '4a59f5462d71b1d8299639e087515308a1c6fc710c39a80bad256aa5d0360a25',
    REVIEW.parent / '00492/turn-0003-audit.json': '67edf009ba4f616647fe0b4314abb36e3876cfc8b33c32ba3f0eebfc0957888c',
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
    raise RuntimeError('Editorially quarantined: ODER pronunciation requires a new recording')
    for path, sha in PINS.items():
        if r.digest(path) != sha:
            raise ValueError('Pinned source or prior audit changed')
    for turn, old, new in ((0, 'un-bedingung', 'UND-Bedingung'), (3, 'uder-bedingung', 'ODER-Bedingung')):
        original = r.read(REVIEW.parent / '00492' / f'turn-{turn:04d}-audit.json')
        if (sum(w['word'].lower().strip('.,!?') == old for w in original['parakeetWords']) != 1 or
                not r.strict_match(original['text'], original['whisperWords']) or
                not r.strict_match(original['text'], normalized(original['parakeetWords'], {old: new}))):
            raise ValueError('Original mismatch exceeds the pinned variants')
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
        return first, normalized(second, {'un-bedingung': 'UND-Bedingung', 'uder-bedingung': 'ODER-Bedingung'}), duration, windows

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
            'basis': 'Only the two pinned Parakeet spellings Un-Bedingung and Uder-Bedingung are normalized to UND and ODER. Whisper independently matched both source turns; the spelled code letters, both versus at least one condition, inclusive OR, all other words, polarity, quiet and ending remain strict. Fresh raw ASR is retained.',
            'humanListeningReview': False}
        r.save(output / 'scoped-results.json', {'sourceSha256': PINS[BATCH / 'original.mp3'], 'results': [row]})
        print(json.dumps({'output': str(output), 'passed': 1, 'humanListeningReview': False}))


if __name__ == '__main__':
    main()
