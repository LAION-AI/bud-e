"""Re-review one pinned article-inflection variant, preserving raw ASR."""
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('scoped453_review', HERE / 'review-fleet-podcasts.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
ROOT = Path('/mnt/md3/spirit/bude-podcast-production')
BATCH = ROOT / 'fleet-de-20261115/batches/retake-technical-short-qa-01'
REVIEW = BATCH / 'private-reviews/review-4bdsyezx/results.json'
INVENTORY = ROOT / 'audio-cleanup-20261115/inventory-before-fleet-adoption.json'
MANIFEST = ROOT / 'fleet-de-20261115/tasks/retake-technical-short-qa-01/materialized.json'
MODEL = ROOT / 'audio-cleanup-20261115/parakeet-int8'
PINS = {
    REVIEW: '404976ae40c5252444fdb65ea0ea89afae88ca86d5fd9cc13f665eac163fb920',
    BATCH / 'original.mp3': '3fe30b5569f537f9870d306afe178e951b44e08695dd95ac7a0d85aa6cf6a869',
    BATCH / 'report.json': '4fdf8b0a166121ea3a87e533bd9b860ee7caba4bed38b35b1f33dcf53e03ab5e',
    BATCH / 'mapping.json': '18005291fadb8e6f20eddb0695db59cb500772ff7abb7959ca5fa1b9f5912e43',
    BATCH / 'episode.json': '088b69099ace2dff6eb671bed3f3af0d6c1a797fd5281aac2eb938393c31af34',
    REVIEW.parent / '00453/turn-0004-audit.json': 'ab84bc770150003628352720ccd4394cbf088033848cb0443820dda9d25f9a6c',
    INVENTORY: '03f7ddc52f9ef7bd7762e22d9dde78474f6bca23737f3e205114aa8c5f23a7c7',
}


def normalized(words):
    result = [dict(word) for word in words]
    tokens = [w['word'].lower().strip('.,!?') for w in result]
    hits = [i for i in range(len(tokens)-1) if tokens[i:i+2] == ['ein', 'gestarteten']]
    if len(hits) > 1:
        raise ValueError('Unexpected repeated inflection context')
    if hits:
        result[hits[0]]['word'] = 'einen'
    return result


def main():
    for path, sha in PINS.items():
        if r.digest(path) != sha:
            raise ValueError('Pinned source or prior audit changed')
    original = r.read(REVIEW.parent / '00453/turn-0004-audit.json')
    if (sum(w['word'].lower().strip('.,!?') == 'gestarteten' for w in original['whisperWords']) != 1 or
            not r.strict_match(original['text'], original['parakeetWords']) or
            not r.strict_match(original['text'], normalized(original['whisperWords']))):
        raise ValueError('Original mismatch is not exclusively the name spelling')
    original_read, original_validate, original_recognize = r.read, r.validate_batch, r.recognize
    full_mapping = original_read(BATCH / 'mapping.json')
    selected = [m for m in full_mapping if m['originalInventoryIndex'] == 453]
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
        output = Path(tempfile.mkdtemp(prefix='scoped-453-', dir=BATCH / 'private-reviews'))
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
            'basis': 'Only the article ending ein before gestarteten is normalized to einen in this pinned case. Both recognizers, the execution indicator, every other word, negation, quiet and ending remain strict. Fresh raw ASR is retained.',
            'humanListeningReview': False}
        r.save(output / 'scoped-results.json', {'sourceSha256': PINS[BATCH / 'original.mp3'], 'results': [row]})
        print(json.dumps({'output': str(output), 'passed': 1, 'humanListeningReview': False}))


if __name__ == '__main__':
    main()
