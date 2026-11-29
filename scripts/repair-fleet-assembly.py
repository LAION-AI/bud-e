"""Reassemble independently verified retake chunks, then re-audit both ASRs.

No synthesis, no clip trimming, no text waiver, no publication. Each attempt
is private and retains its own proof; both models and source hashes are pinned.
"""
import argparse
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('assembly_fleet_review', HERE / 'review-fleet-podcasts.py')
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)
PRIVATE = Path('/mnt/md3/spirit/bude-podcast-production').resolve()
CLEANUP = PRIVATE / 'audio-cleanup-20261115'
ALLOWED = {'assembled ASR mismatch', 'assembled audio has unverified tail',
           'assembled audio contains silence longer than 1 second'}


def checked_parts(result_path, row):
    if row.get('passed') is not False or not row.get('reasons') or not set(row['reasons']) <= ALLOWED:
        raise ValueError('Only failed assembly gates can be retried')
    batch = result_path.parents[2]
    if review.digest(batch / 'original.mp3') != row['sourceSha256'] or review.digest(batch / 'report.json') != row['reportSha256']:
        raise ValueError('Original audio or report changed')
    parts = row['asrProof']['parts']
    if not parts or ' '.join(p['text'] for p in parts) != row['exactText']:
        raise ValueError('Parts differ from approved text')
    paths = []
    for p in parts:
        path = result_path.parent / f'{row["originalInventoryIndex"]:05d}' / f'part-{p["turn"]:04d}.wav'
        if (review.digest(path) != p['sha256'] or not review.strict_match(p['text'], p['whisperWords']) or
                not review.strict_match(p['text'], p['parakeetWords'])):
            raise ValueError('Part hash or independent text proof failed')
        paths.append(path)
    return paths


def assemble(paths, padding, output):
    args = ['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1']
    for p in paths:
        args += ['-i', str(p)]
    filters = [f'[{i}:a]apad=pad_dur={padding if i + 1 < len(paths) else 0}[p{i}]' for i in range(len(paths))]
    filters.append(''.join(f'[p{i}]' for i in range(len(paths))) + f'concat=n={len(paths)}:v=0:a=1[out]')
    review.command(args + ['-filter_complex_threads', '1', '-filter_complex', ';'.join(filters),
                           '-map', '[out]', '-ar', '48000', '-ac', '1', '-c:a', 'pcm_s16le', str(output)])
    output.chmod(0o600)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('result', type=Path)
    parser.add_argument('--indices', required=True)
    args = parser.parse_args()
    source = args.result.resolve()
    if not source.is_relative_to(PRIVATE) or source.name != 'results.json':
        parser.error('Select the original private fleet results.json')
    selected = [int(i) for i in args.indices.split(',')]
    if len(selected) != len(set(selected)):
        parser.error('Duplicate index')
    data = review.read(source)
    rows = [r for r in data['results'] if r['originalInventoryIndex'] in selected]
    if len(rows) != len(selected):
        parser.error('Each selected result must occur exactly once')
    paths = {r['originalInventoryIndex']: checked_parts(source, r) for r in rows}
    os.umask(0o077)
    with open(PRIVATE / '.fleet-retake-review.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for variable in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
            os.environ[variable] = '2'
        from faster_whisper import WhisperModel
        whisper = WhisperModel(str(review.WHISPER_SMALL), device='cpu', compute_type='int8', cpu_threads=2, local_files_only=True)
        para = review.asr.build_model(CLEANUP / 'parakeet-int8', 2)
        parent = source.parent / 'assembly-repairs'
        parent.mkdir(mode=0o700, exist_ok=True)
        out = Path(tempfile.mkdtemp(prefix='repair-', dir=parent))
        results = []
        for row in rows:
            idx = row['originalInventoryIndex']
            folder = out / f'{idx:05d}'
            folder.mkdir(mode=0o700)
            attempts = []
            for n, padding in enumerate((0.0, .08, .3)):
                audio = folder / f'attempt-{n}.wav'
                assemble(paths[idx], padding, audio)
                a, b, duration, windows = review.recognize(whisper, para, audio)
                quiet = review.cleanup.quiet_intervals(review.samples(audio))
                checks = [review.cleanup.transcript_check(row['exactText'], words) for words in (a, b)]
                valid = (all(review.strict_match(row['exactText'], words) for words in (a, b)) and
                         all(c['anchor'] and len(words) == c['anchor']['index'] + 1 for c, words in zip(checks, (a, b))) and
                         not any(end - start > 1 for start, end in quiet))
                attempts.append({'paddingSeconds': padding, 'path': str(audio), 'sha256': review.digest(audio),
                                 'whisperWords': a, 'parakeetWords': b, 'parakeetWindows': windows,
                                 'quietIntervals': quiet, 'passed': bool(valid)})
                if valid:
                    break
            last = attempts[-1]
            result = {**row, 'passed': last['passed'], 'reasons': [] if last['passed'] else ['reassembled ASR or quiet gate failed'],
                      'path': last['path'], 'sha256': last['sha256'], 'duration': duration, 'words': a,
                      'asrProof': {**row['asrProof'], 'whisperWords': a, 'parakeetWords': b, 'parakeetWindows': windows},
                      'assemblyRepair': {'originalReviewPath': str(source), 'originalReviewSha256': review.digest(source),
                                         'attempts': attempts, 'sourceClipsUnchanged': True, 'humanListeningReview': False}}
            review.save(folder / 'result.json', result)
            results.append(result)
        review.save(out / 'results.json', {'sourceSha256': data['sourceSha256'], 'results': results})
        print(json.dumps({'output': str(out / 'results.json'), 'passed': sum(r['passed'] for r in results),
                          'total': len(results)}), flush=True)


if __name__ == '__main__':
    main()
