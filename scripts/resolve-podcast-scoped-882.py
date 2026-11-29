"""Re-review only the pinned two word-boundary homophones, preserving raw ASR."""
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('scoped882_review', HERE / 'review-fleet-podcasts.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
ROOT = Path('/mnt/md3/spirit/bude-podcast-production')
BATCH = ROOT / 'fleet-de-20261115/batches/retake-kapselung-revision-04'
REVIEW = BATCH / 'private-reviews/review-i_nzql2y/results.json'
INVENTORY = ROOT / 'audio-cleanup-20261115/inventory-before-fleet-adoption.json'
MANIFEST = ROOT / 'fleet-de-20261115/tasks/retake-kapselung-revision-04/materialized.json'
MODEL = ROOT / 'audio-cleanup-20261115/parakeet-int8'
PINS = {
    REVIEW: '37f6ca04135acb56fe6e95eeee251cbd7e07d4a74367554711702358589ee586',
    BATCH / 'original.mp3': '567b15bb061ab41a16af2b52b143d409f428e85a07dae711980def7913823e53',
    BATCH / 'report.json': '2257c3e1d3dfbd152edf4b587c1a5997a0a0d02e92b856eff3368b99e330b7d2',
    BATCH / 'mapping.json': 'e78ab55cd9c0aef617db0e06fb89358984ea7a17936ba74c16f32a31d0662328',
    BATCH / 'episode.json': 'e9eaf9ce6025af37c4cdb3ac9ed8b608e6d07e859011db6af501cf716bb4bf18',
    REVIEW.parent / '00882/turn-0000-audit.json': '88e79e1183ea361e3daecf55436216c0b5369aaee97f446af16a7387efd4b2b0',
    INVENTORY: '03f7ddc52f9ef7bd7762e22d9dde78474f6bca23737f3e205114aa8c5f23a7c7',
}


def normalized(words):
    result = [dict(word) for word in words]
    tokens = [w['word'].lower().strip('.,!?') for w in result]
    for context, replacement in ((['denn', 'inneren'], 'Den'), (['gut', 'haben'], 'Guthaben')):
        hits = [i for i in range(len(tokens)-1) if tokens[i:i+2] == context]
        if len(hits) > 1:
            raise ValueError('Repeated scoped homophone context')
        if hits:
            i = hits[0]
            result[i]['word'] = replacement
            if context[0] == 'gut':
                result[i]['word'] += '.' if result[i+1]['word'].endswith('.') else ''
                del result[i+1]
            tokens = [w['word'].lower().strip('.,!?') for w in result]
    return result


def main():
    for path, sha in PINS.items():
        if r.digest(path) != sha:
            raise ValueError('Pinned source or prior audit changed')
    original = r.read(REVIEW.parent / '00882/turn-0000-audit.json')
    if (not any(w['word'].lower() == 'denn' for w in original['whisperWords']) or
            not r.strict_match(original['text'], original['parakeetWords']) or
            not r.strict_match(original['text'], normalized(original['whisperWords']))):
        raise ValueError('Original mismatch is not exclusively the name spelling')
    original_read, original_validate, original_recognize = r.read, r.validate_batch, r.recognize
    full_mapping = original_read(BATCH / 'mapping.json')
    selected = [m for m in full_mapping if m['originalInventoryIndex'] == 882]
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
        output = Path(tempfile.mkdtemp(prefix='scoped-882-', dir=BATCH / 'private-reviews'))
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
            'basis': 'Only the Whisper homophone spelling denn for den and the word split Gut haben for Guthaben are normalized in this pinned case. Both explicit negations, all other words, polarity, quiet and ending remain strict. Fresh raw ASR is retained.',
            'humanListeningReview': False}
        r.save(output / 'scoped-results.json', {'sourceSha256': PINS[BATCH / 'original.mp3'], 'results': [row]})
        print(json.dumps({'output': str(output), 'passed': 1, 'humanListeningReview': False}))


if __name__ == '__main__':
    main()
