"""Local independent Parakeet v3 INT8 audit; never uploads audio or approves cuts.

CPU-only by default, two ONNX threads, resumable hash-bound private caches.
Timestamps are token emission times, NOT forced-aligned word endings.
"""
import argparse
from dataclasses import asdict
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import time

ROOTS = [Path('/mnt/md3/spirit/bude-podcast-production'), Path('/var/lib/bude-podcast-production')]
MODEL_REPO = 'istupakov/parakeet-tdt-0.6b-v3-onnx'
MODEL_REVISION = '8f23f0c03c8761650bdb5b40aaf3e40d2c15f1ce'
DEFAULT_ROOT = ROOTS[0] / 'audio-cleanup-20261115'
SAMPLE_RATE = 16000
MAX_WINDOW_SAMPLES = 28 * SAMPLE_RATE
WINDOWING_ALGORITHM = 'disjoint-quiet-10ms-minus42db-v1'
QUIET_SEARCH_SAMPLES = 4 * SAMPLE_RATE
QUIET_MINIMUM_SAMPLES = SAMPLE_RATE // 10


def private_path(value):
    path = Path(value).resolve()
    if not any(path.is_relative_to(root.resolve()) and path != root.resolve() for root in ROOTS):
        raise ValueError('Use an explicit private production path')
    return path


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix(path.suffix + '.pending')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2))
    temporary.chmod(0o600)
    temporary.replace(path)


def build_model(model_dir, threads):
    # Set limits before importing numerical libraries. No global GPU allocation.
    for name in ['OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS']:
        os.environ[name] = str(threads)
    import onnxruntime as ort
    import onnx_asr
    from huggingface_hub import snapshot_download
    model_dir = private_path(model_dir)
    model_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not (model_dir / 'encoder-model.int8.onnx').exists():
        snapshot_download(MODEL_REPO, revision=MODEL_REVISION, local_dir=str(model_dir),
                          allow_patterns=['config.json', 'vocab.txt', '*int8.onnx', 'nemo128.onnx'])
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    options.add_session_config_entry('session.intra_op.allow_spinning', '0')
    options.add_session_config_entry('session.inter_op.allow_spinning', '0')
    model = onnx_asr.load_model('nemo-parakeet-tdt-0.6b-v3', path=model_dir,
                               quantization='int8', sess_options=options,
                               providers=['CPUExecutionProvider']).with_timestamps()
    return model


def window_ranges(waveform):
    """Cover every decoded sample once, preferring quiet cuts near the limit.

    Quiet means at least 100 ms of consecutive 10 ms RMS frames below -42 dB.
    Search the last four seconds of each bounded window, using the midpoint of
    the latest qualifying interval. A hard cut is explicit evidence, not an
    assertion that the speech at that boundary was recognized correctly.
    """
    import numpy as np
    block = SAMPLE_RATE // 100
    count = len(waveform) // block
    quiet = []
    if count:
        frames = waveform[:count * block].reshape(count, block)
        mask = np.sqrt(np.mean(frames.astype('float64') ** 2, axis=1)) < 10 ** (-42 / 20)
        first = None
        for index, value in enumerate([*mask, False]):
            if value and first is None:
                first = index
            if not value and first is not None:
                if (index - first) * block >= QUIET_MINIMUM_SAMPLES:
                    quiet.append((first * block, index * block))
                first = None
    ranges = []
    start = 0
    while start < len(waveform):
        limit = min(start + MAX_WINDOW_SAMPLES, len(waveform))
        end = limit
        kind = 'recording-end' if limit == len(waveform) else 'hard-limit-no-quiet'
        interval = None
        if limit < len(waveform):
            search_start = max(start, limit - QUIET_SEARCH_SAMPLES)
            for a, b in reversed(quiet):
                a, b = max(a, search_start), min(b, limit)
                if b - a >= QUIET_MINIMUM_SAMPLES:
                    end = (a + b) // 2
                    kind, interval = 'quiet-midpoint', [a, b]
                    break
        ranges.append({'startSample': start, 'endSample': end,
                       'limitSample': limit, 'cutBeforeLimitSamples': limit - end,
                       'cutKind': kind, 'quietIntervalSamples': interval})
        start = end
    return ranges


def cache_matches(prior, digest):
    return (prior.get('sha256') == digest and prior.get('modelRevision') == MODEL_REVISION
            and prior.get('windowingAlgorithm') == WINDOWING_ALGORITHM)


def recognize(model, path):
    import subprocess
    import numpy as np
    decoded = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1',
                              '-i', str(path), '-ar', '16000', '-ac', '1',
                              '-f', 'f32le', '-'], capture_output=True, check=True)
    waveform = np.frombuffer(decoded.stdout, dtype='<f4')
    duration = len(waveform) / SAMPLE_RATE
    # No overlap, text deduplication, or discarded short remainder. Raw records
    # retain exact PCM boundaries and document any unavoidable hard-limit cut.
    windows = []
    for bounds in window_ranges(waveform):
        start, end = bounds['startSample'], bounds['endSample']
        part = waveform[start:end]
        result = model.recognize(part, sample_rate=SAMPLE_RATE)
        record = asdict(result)
        record['offsetSeconds'] = start / SAMPLE_RATE
        record['windowingAlgorithm'] = WINDOWING_ALGORITHM
        record['windowing'] = {**bounds, 'sampleRate': SAMPLE_RATE,
                               'maximumSamples': MAX_WINDOW_SAMPLES,
                               'quietThresholdDb': -42, 'quietMinimumSamples': QUIET_MINIMUM_SAMPLES,
                               'quietSearchSamples': QUIET_SEARCH_SAMPLES}
        windows.append(record)
    return duration, windows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paths', nargs='*')
    parser.add_argument('--list', type=Path, help='Private JSON list of exact audio paths')
    parser.add_argument('--model-dir', type=Path, default=DEFAULT_ROOT / 'parakeet-int8')
    parser.add_argument('--threads', type=int, choices=[1, 2], default=2)
    parser.add_argument('--limit', type=int)
    args = parser.parse_args()
    values = json.loads(private_path(args.list).read_text()) if args.list else args.paths
    paths = [private_path(p) for p in values]
    if any(p.suffix not in ('.wav', '.mp3') for p in paths) or not paths:
        parser.error('Select existing private WAV/MP3 teaching recordings')
    if args.limit is not None:
        paths = paths[:args.limit]
    started = time.monotonic()
    model = build_model(args.model_dir, args.threads)
    print(json.dumps({'modelReadySeconds': round(time.monotonic() - started, 3),
                      'model': MODEL_REPO, 'revision': MODEL_REVISION,
                      'provider': 'CPUExecutionProvider', 'threads': args.threads}), flush=True)
    for index, path in enumerate(paths, 1):
        target = path.with_name(path.stem + '.parakeet-asr.json')
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        prior = json.loads(target.read_text()) if target.exists() else {}
        if cache_matches(prior, digest):
            print(json.dumps({'index': index, 'total': len(paths), 'cached': True, 'path': str(path),
                              'transcript': prior['transcript']}, ensure_ascii=False), flush=True)
            continue
        before = time.monotonic()
        duration, windows = recognize(model, path)
        elapsed = time.monotonic() - before
        result = {'sha256': digest, 'model': MODEL_REPO, 'modelRevision': MODEL_REVISION,
                  'windowingAlgorithm': WINDOWING_ALGORITHM,
                  'library': importlib.metadata.version('onnx-asr'), 'provider': 'CPUExecutionProvider',
                  'threads': args.threads, 'durationSeconds': duration, 'elapsedSeconds': elapsed,
                  'timestampsKind': 'token emission times, not forced-aligned word ends',
                  'transcript': ' '.join(w['text'] for w in windows), 'windows': windows,
                  'humanListeningReview': False}
        save(target, result)
        print(json.dumps({'index': index, 'total': len(paths), 'path': str(path),
                          'audioSeconds': round(duration, 3), 'asrSeconds': round(elapsed, 3),
                          'transcript': result['transcript']}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
