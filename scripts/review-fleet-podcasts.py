"""Review completed private fleet retakes; never submit, adopt, or publish.

Run in a private venv containing faster-whisper, num2words, numpy, onnx-asr,
onnxruntime and huggingface-hub. Models must already exist locally. One global
nonblocking lock prevents concurrent model review. Outputs are immutable versions.
"""
import argparse
import fcntl
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile

import podcast_audio_cleanup as cleanup

PRIVATE = Path('/mnt/md3/spirit/bude-podcast-production').resolve()
WHISPER_SMALL = Path('/var/lib/bude-podcast-production/atommodell-20261109/asr-model/models--Systran--faster-whisper-small/snapshots/536b0662742c02347bc0e980a01041f333bce120').resolve()
SCRIPTS = Path(__file__).resolve().parent


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


review = module('fleet_original_review', 'review-learning-podcasts.py')
asr = module('fleet_parakeet', 'podcast-parakeet-asr.py')
renderer = module('fleet_cleanup_render', 'cleanup-learning-podcasts.py')


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def save(path, data):
    path = Path(path)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as out:
        json.dump(data, out, ensure_ascii=False, indent=2)


def validate_batch(episode, mapping, report, inventory):
    if episode.get('language') != 'de' or episode.get('options', {}).get('best_of') != 8:
        raise ValueError('Only German Best-of-8 retakes')
    if report.get('job', {}).get('state') != 'completed' or review.without_nulls(report.get('script')) != review.without_nulls(episode):
        raise ValueError('Completed report script differs from episode')
    turns = episode['turns']
    timeline = report.get('timeline', [])
    speech = [i for i, t in enumerate(turns) if t.get('type') == 'speech']
    if [t.get('turn') for t in timeline] != speech:
        raise ValueError('Missing, duplicated or reordered report turns')
    last_end = 0.0
    for t in timeline:
        a, b = t.get('start_s'), t.get('end_s')
        if t.get('text') != turns[t['turn']]['text'] or not all(isinstance(x, (int, float)) and math.isfinite(x) for x in (a, b)) or not 0 <= a < b or a < last_end - .01:
            raise ValueError('Invalid timeline or mismatched report turn text')
        last_end = b
    used, indices = set(), set()
    if not isinstance(mapping, list) or not mapping:
        raise ValueError('Empty mapping')
    for m in mapping:
        index = m.get('originalInventoryIndex')
        if m.get('kind') != 'retake' or type(index) is not int or index < 0 or index >= len(inventory['entries']) or index in indices:
            raise ValueError('Invalid or duplicate retake index')
        e = inventory['entries'][index]
        if e['index'] != index or m.get('originalIdentity') != e['identity'] or m.get('originalLesson') != e['lesson']:
            raise ValueError('Mapping does not match exact original identity')
        revision = m.get('editorialRevision')
        if revision is None:
            if m.get('replacementText') != e['text']:
                raise ValueError('Unmarked revision of original text')
        elif (not isinstance(revision, dict) or revision.get('approved') is not True or
              revision.get('beforeText') != e['text'] or revision.get('afterText') != m.get('replacementText') or
              not isinstance(revision.get('afterText'), str) or not revision['afterText'].strip() or
              not isinstance(revision.get('reason'), str) or not revision['reason'].strip()):
            raise ValueError('Editorial revision must be explicit, approved, reasoned and source-bound')
        a, b = m.get('firstTurn'), m.get('endTurn')
        if type(a) is not int or type(b) is not int or not 0 <= a < b <= len(turns):
            raise ValueError('Invalid turn interval')
        selected = list(range(a, b))
        if any(i not in speech or i in used for i in selected):
            raise ValueError('Overlapping mapping or nonspeech turn')
        if ' '.join(turns[i]['text'] for i in selected) != m['replacementText']:
            raise ValueError('Replacement chunks differ from approved replacement text')
        used.update(selected); indices.add(index)
    if used != set(speech):
        raise ValueError('Unmapped speech')


def check_source_hashes(audio, report, manifest):
    if digest(audio) != manifest.get('audioSha256') or digest(report) != manifest.get('reportSha256'):
        raise ValueError('Stale source audio or report hash')


def strict_match(text, words):
    """No fuzzy approval; first full prefix must match, including numbers/polarity."""
    c = cleanup.transcript_check(text, words)
    return bool(c['anchor'] and c['joinedEqual'] and not c['match'].get('protectedDifference'))


def shorten_boundary_quiet(ranges, edits, quiet):
    if ranges:
        last_start, last_end = ranges[-1]
        tail = next(((a, b) for a, b in quiet if a <= last_end <= b + .001
                     and last_end - a > .4 and a + .2 > last_start), None)
        if tail:
            shortened = tail[0] + .2
            ranges[-1] = [last_start, shortened]
            edits.append({'kind': 'shorten-measured-boundary-quiet', 'from': shortened, 'to': last_end})


def command(args):
    p = subprocess.run(args, capture_output=True, check=False, timeout=300)
    if p.returncode:
        raise RuntimeError(p.stderr.decode(errors='replace')[-2000:])
    return p.stdout


def samples(path):
    import numpy as np
    raw = command(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1', '-i', str(path), '-ar', '16000', '-ac', '1', '-f', 'f32le', '-'])
    return np.frombuffer(raw, dtype='<f4')


def recognize(model, para, path):
    first = review.transcribe(model, path)
    duration, windows = asr.recognize(para, path)
    return first, cleanup.parakeet_words({'windows': windows}), duration, windows


def process(batch, inventory, source_manifest, whisper, para, out):
    episode, mapping, report = (read(batch / n) for n in ('episode.json', 'mapping.json', 'report.json'))
    validate_batch(episode, mapping, report, inventory)
    check_source_hashes(batch / 'original.mp3', batch / 'report.json', source_manifest)
    source_sha = digest(batch / 'original.mp3')
    timeline = {t['turn']: t for t in report['timeline']}
    results = []
    for m in mapping:
        idx = m['originalInventoryIndex']
        folder = out / f'{idx:05d}'
        folder.mkdir(mode=0o700)
        parts, proofs, reasons = [], [], []
        base_result = {'originalInventoryIndex': idx, 'originalLesson': m['originalLesson'],
                       'originalIdentity': m['originalIdentity'], 'exactText': m['replacementText'],
                       'originalText': inventory['entries'][idx]['text'],
                       'editorialRevision': m.get('editorialRevision'),
                       'sourceSha256': source_sha, 'reportSha256': digest(batch/'report.json'),
                       'humanListeningReview': False}
        for turn in range(m['firstTurn'], m['endTurn']):
            t = timeline[turn]; text = episode['turns'][turn]['text']
            raw = folder / f'raw-{turn:04d}.wav'
            command(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1', '-ss', str(t['start_s']), '-t', str(t['end_s']-t['start_s']), '-i', str(batch/'original.mp3'), '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', str(raw)])
            raw.chmod(0o600)
            a, b, duration, windows = recognize(whisper, para, raw)
            quiet = cleanup.quiet_intervals(samples(raw))
            raw_proof = {'turn': turn, 'rawPath': str(raw), 'rawSha256': digest(raw),
                         'sourceSha256': source_sha, 'reportSha256': base_result['reportSha256'],
                         'sourceStart': t['start_s'], 'sourceEnd': t['end_s'], 'duration': duration,
                         'text': text, 'whisperWords': a, 'parakeetWords': b,
                         'parakeetWindows': windows, 'quietIntervals': quiet,
                         'whisperRevision': '536b0662742c02347bc0e980a01041f333bce120',
                         'parakeetRevision': asr.MODEL_REVISION, 'language': 'de'}
            save(folder / f'turn-{turn:04d}-audit.json', raw_proof)
            if not strict_match(text, a) or not strict_match(text, b):
                reasons.append(f'turn {turn}: independent ASR mismatch'); continue
            ac, bc = cleanup.transcript_check(text, a), cleanup.transcript_check(text, b)
            tail = len(a) > ac['anchor']['index'] + 1 or len(b) > bc['anchor']['index'] + 1
            end = cleanup.safe_final_cut(text, a, b, quiet, duration) if tail else duration
            if end is None:
                reasons.append(f'turn {turn}: off-script tail has no safe quiet boundary'); continue
            ranges, edits, empty = cleanup.keep_ranges(duration, quiet, end=end)
            # Consecutive independently quiet clip guards can add up to an
            # unintended long pause after concatenation. Shorten only measured
            # trailing quiet, retaining 200 ms for a safe 100 ms fade. The
            # assembled result is independently recognized again below.
            shorten_boundary_quiet(ranges, edits, quiet)
            fades, problems = cleanup.fade_windows(ranges, quiet, duration)
            for (start, _), fade in zip(ranges, fades):
                if start > .01:
                    if any(a <= start + .001 and b >= start + .1 for a, b in quiet):
                        fade['in'] = .1
                    else:
                        problems.append('No measured 100 ms quiet fade-in')
            if empty or problems:
                reasons.append(f'turn {turn}: unsafe fade or silent clip'); continue
            part = folder / f'part-{turn:04d}.wav'
            renderer.render_clip({'source': str(batch/'original.mp3'), 'sourceOffset': t['start_s'], 'duration': duration}, {'keepRanges': ranges, 'fades': fades}, part)
            parts.append(part)
            proofs.append({'turn': turn, 'rawSha256': digest(raw), 'text': text, 'whisperWords': a, 'parakeetWords': b, 'parakeetWindows': windows, 'keepRanges': ranges, 'edits': edits, 'sha256': digest(part)})
        if reasons:
            result = {**base_result, 'passed': False, 'reasons': reasons, 'parts': proofs}
            save(folder/'result.json', result); results.append(result); continue
        output = folder / 'retake.wav'
        args = ['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1']
        for p in parts: args += ['-i', str(p)]
        filters = []
        for i in range(len(parts)):
            filters.append(f'[{i}:a]apad=pad_dur={0.17 if i+1<len(parts) else 0}[p{i}]')
        filters.append(''.join(f'[p{i}]' for i in range(len(parts))) + f'concat=n={len(parts)}:v=0:a=1[out]')
        command(args + ['-filter_complex_threads', '1', '-filter_complex', ';'.join(filters), '-map', '[out]', '-ar', '48000', '-ac', '1', '-c:a', 'pcm_s16le', str(output)])
        output.chmod(0o600)
        a, b, duration, windows = recognize(whisper, para, output)
        quiet = cleanup.quiet_intervals(samples(output))
        if any(y-x > 1 for x, y in quiet): reasons.append('assembled audio contains silence longer than 1 second')
        if not strict_match(m['replacementText'], a) or not strict_match(m['replacementText'], b): reasons.append('assembled ASR mismatch')
        for words in (a, b):
            check = cleanup.transcript_check(m['replacementText'], words)
            if not check['anchor'] or len(words) > check['anchor']['index']+1: reasons.append('assembled audio has unverified tail')
        check_source_hashes(batch/'original.mp3', batch/'report.json', source_manifest)
        result = {**base_result, 'path': str(output), 'sha256': digest(output), 'duration': duration, 'words': a, 'asrProof': {'whisperModel': 'Systran/faster-whisper-small', 'whisperRevision': '536b0662742c02347bc0e980a01041f333bce120', 'language': 'de', 'whisperWords': a, 'parakeetWords': b, 'parakeetWindows': windows, 'parakeetRevision': asr.MODEL_REVISION, 'parts': proofs}, 'passed': not reasons, 'reasons': reasons}
        save(folder/'result.json', result); results.append(result)
    save(out/'results.json', {'sourceSha256': source_sha, 'results': results})
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('batch', type=Path); parser.add_argument('--inventory', type=Path, required=True)
    parser.add_argument('--materialized', type=Path, required=True, help='Fleet materialized.json with audioSha256 and reportSha256')
    parser.add_argument('--whisper-model', type=Path, required=True, help='Existing local faster-whisper small model directory')
    parser.add_argument('--parakeet-model', type=Path, required=True)
    args = parser.parse_args()
    for p in (args.batch, args.inventory, args.materialized, args.parakeet_model):
        if not p.resolve().is_relative_to(PRIVATE) or not p.exists(): parser.error('All paths must exist in private production storage')
    if args.whisper_model.resolve() != WHISPER_SMALL or not args.whisper_model.exists(): parser.error('Use the pinned existing faster-whisper-small snapshot')
    if not (args.parakeet_model/'encoder-model.int8.onnx').is_file() or not (args.whisper_model/'model.bin').is_file(): parser.error('Models must be installed locally; downloads are not allowed')
    os.umask(0o077)
    with open(PRIVATE / '.fleet-retake-review.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ep, mp, rp = (read(args.batch/n) for n in ('episode.json', 'mapping.json', 'report.json'))
        inv, manifest = read(args.inventory), read(args.materialized)
        validate_batch(ep, mp, rp, inv); check_source_hashes(args.batch/'original.mp3', args.batch/'report.json', manifest)
        for name in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'): os.environ[name] = '2'
        from faster_whisper import WhisperModel
        whisper = WhisperModel(str(args.whisper_model), device='cpu', compute_type='int8', cpu_threads=2, local_files_only=True)
        para = asr.build_model(args.parakeet_model, 2)
        parent = args.batch/'private-reviews'; parent.mkdir(mode=0o700, exist_ok=True)
        out = Path(tempfile.mkdtemp(prefix='review-', dir=parent))
        results = process(args.batch, inv, manifest, whisper, para, out)
        print(json.dumps({'output': str(out), 'passed': sum(x['passed'] for x in results), 'total': len(results)}))


if __name__ == '__main__': main()
