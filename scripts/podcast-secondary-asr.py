"""Focused offline medium-Whisper diagnostics; never accept or publish audio.

Requires the shared ASR lock and the same 4 GiB / 150% CPU cgroup as primary
reviews. Only the existing local snapshot is used; downloads are forbidden.
Raw source and model hashes are verified before and after recognition.
"""
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PRIVATE = Path('/mnt/md3/spirit/bude-podcast-production')
ROOTS = (PRIVATE, Path('/var/lib/bude-podcast-production'))
MODEL = Path('/var/lib/bude-podcast-production/secondary-asr-model/models--Systran--faster-whisper-medium/snapshots/08e178d48790749d25932bbc082711ddcfdfbc4f')
REVISION = '08e178d48790749d25932bbc082711ddcfdfbc4f'


def digest(path):
    value = hashlib.sha256()
    with open(path, 'rb') as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b''): value.update(part)
    return value.hexdigest()


def main():
    paths = [Path(value).resolve() for value in sys.argv[1:]]
    if not paths or any(not p.is_file() or not any(p.is_relative_to(root) for root in ROOTS) or
                        p.suffix not in ('.wav', '.mp3') for p in paths):
        raise ValueError('Select exact existing private teaching-audio clips')
    if not (MODEL / 'model.bin').is_file():
        raise ValueError('Pinned medium model must already exist locally')
    spec = importlib.util.spec_from_file_location('secondary_limits', HERE / 'review-new-lesson-retakes.py')
    limits = importlib.util.module_from_spec(spec); spec.loader.exec_module(limits); limits.check_limits()
    os.umask(0o077)
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', OMP_NUM_THREADS='2', OPENBLAS_NUM_THREADS='2', MKL_NUM_THREADS='2')
    with open(PRIVATE / '.fleet-retake-review.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        model_files = {str(p): digest(p) for p in sorted(MODEL.rglob('*')) if p.is_file()}
        from faster_whisper import WhisperModel
        model = WhisperModel(str(MODEL), device='cpu', compute_type='int8', cpu_threads=2, local_files_only=True)
        for path in paths:
            sha = digest(path); output = path.with_name(path.stem + '.medium-offline-asr.json')
            prior = json.loads(output.read_bytes()) if output.exists() else {}
            if prior.get('sha256') == sha and prior.get('modelFilesSha256') == model_files and prior.get('threads') == 2:
                print(json.dumps({'path': str(path), 'cached': True, 'transcript': prior['transcript']}), flush=True); continue
            segments, _ = model.transcribe(str(path), language='de', word_timestamps=True, condition_on_previous_text=False, beam_size=5)
            words = [{'word': word.word.strip(), 'start': word.start, 'end': word.end, 'probability': word.probability}
                     for segment in segments for word in segment.words]
            if digest(path) != sha or model_files != {str(p): digest(p) for p in sorted(MODEL.rglob('*')) if p.is_file()}:
                raise ValueError('Source or local model changed during recognition')
            result = {'schema': 'offline-secondary-asr-v1', 'model': 'faster-whisper-medium', 'modelRevision': REVISION,
                      'modelFilesSha256': model_files, 'threads': 2, 'sha256': sha,
                      'transcript': ' '.join(word['word'] for word in words), 'words': words,
                      'humanListeningReview': False, 'releaseApproved': False, 'purpose': 'diagnosis only'}
            temporary = output.with_suffix('.pending.json')
            temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2)); temporary.chmod(0o600); temporary.replace(output)
            print(json.dumps({'path': str(path), 'transcript': result['transcript'], 'releaseApproved': False}, ensure_ascii=False), flush=True)


if __name__ == '__main__': main()
