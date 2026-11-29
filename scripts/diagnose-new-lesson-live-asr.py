"""Fresh local dual-ASR diagnostic and private candidate; never publish.

Production uses fixed local model paths, an exclusive lock, offline mode and
before/after hashes of evidence and model files. It does not authenticate model
origin, reviewer identity, or prove human listening or content correctness.
"""
import argparse
import fcntl
import hashlib
import importlib.util
import json
import math
import numbers
import os
from pathlib import Path
import re
import time

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('live_lesson_stage', HERE / 'stage-new-lesson-gate.py')
stage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage)
spec = importlib.util.spec_from_file_location('live_binding_builder', HERE / 'create-new-lesson-binding.py')
binding_builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(binding_builder)
fleet = stage.audit.fleet
PRIVATE = fleet.PRIVATE
WHISPER = fleet.WHISPER_SMALL
PARAKEET = PRIVATE / 'audio-cleanup-20261115/parakeet-int8'
_MODEL_HASH_CACHE = {}


def model_digest(path):
    """Hash installed model bytes once per unchanged inode in this process.

    Models are local read-only production inputs, not untrusted uploads. Keep
    ctime as well as mtime, inode and size, so even restoring an old mtime
    cannot reuse a digest after a normal write. Evidence files are never cached.
    """
    def identity():
        info = path.stat()
        return (str(path.resolve()), info.st_dev, info.st_ino, info.st_size,
                info.st_mtime_ns, info.st_ctime_ns)
    before = identity()
    # Some filesystems coarsen metadata timestamps. Never reuse a cache for
    # a model created/changed within the last second (same-clock-tick writes).
    stable = time.time_ns() - before[-1] > 1_000_000_000
    value = _MODEL_HASH_CACHE.get(before) if stable else None
    if value is None:
        value = stage.digest(path)
    if identity() != before:
        raise ValueError('Local model changed while hashing')
    if stable:
        _MODEL_HASH_CACHE[before] = value
    return value


def fingerprint(paths, model_dirs):
    """Bind exact evidence and every installed model file before and after."""
    result = {}
    for p in paths:
        p = Path(p)
        if not p.is_file(): raise ValueError('Missing evidence file')
        result[str(p)] = stage.digest(p)
    for directory in model_dirs:
        directory = Path(directory)
        files = sorted(p for p in directory.rglob('*') if p.is_file())
        if not files: raise ValueError('Missing local model files')
        for p in files:
            result[str(p)] = model_digest(p)
    return result


def order_evidence_paths(work, pins):
    """Keep snapshot bytes stable while validating the live append-only order."""
    if 'orderSnapshotPath' in pins:
        return [Path(pins['orderSnapshotPath']), Path(pins['receiptSnapshotPath'])]
    return [Path(work) / 'order.json']


def registry_scope(provenance, repos):
    """New bindings pin the selected canonical record; legacy ones stay global."""
    expected = provenance.get('registryEntrySha256')
    if expected is None:
        return None
    ident = provenance.get('lessonId')
    if not isinstance(ident, str) or not ident or not re.fullmatch(r'[0-9a-f]{64}', str(expected)):
        raise ValueError('Invalid selected registry binding')
    return (repos, ident, expected)


def registry_evidence_paths(scope, repos):
    return [] if scope is not None else [repo / 'docs/podcast-rollout-de.json' for repo in repos]


def checked_fingerprint(paths, model_dirs, work, pins, scope=None):
    binding_builder.validate_order_snapshot(work, pins)
    if scope is not None:
        repos, ident, expected = scope
        if binding_builder.prepare.registry_entry(repos, ident)[1] != expected:
            raise ValueError('Selected registry entry changed')
    value = fingerprint(paths, model_dirs)
    binding_builder.validate_order_snapshot(work, pins)
    if scope is not None:
        if binding_builder.prepare.registry_entry(repos, ident)[1] != expected:
            raise ValueError('Selected registry entry changed')
        value['registryEntry:' + ident] = expected
    return value


def diagnose(batch, binding_path, turn_review, whole_audit, selection, editorial, recognize, snapshot, repos=stage.review.REPOS):
    """Computational core; callbacks are injectable in synthetic tests only."""
    batch = Path(batch)
    before = snapshot()
    prior = stage.verify_whole_audit(batch, binding_path, turn_review, whole_audit, selection, editorial, repos)
    binding = stage.read(binding_path)
    episode, timeline, _, _ = stage.audit.check_segment(batch, binding, Path(turn_review), repos)
    audio = batch / 'original.mp3'
    samples = fleet.samples(audio)
    duration = len(samples) / 16000
    quiet = fleet.cleanup.quiet_intervals(samples, minimum=.01)
    first, second = recognize(audio)
    # Never infer correctness from the old diagnostic or its ASR word lists.
    for words in (first, second):
        if not isinstance(words, list): raise ValueError('Missing fresh ASR word list')
        end = 0.0
        for word in words:
            if (not isinstance(word, dict) or any(isinstance(word.get(k),bool) or not isinstance(word.get(k),numbers.Real) or
                    not math.isfinite(word.get(k)) for k in ('start','end')) or word['start'] < end):
                raise ValueError('Overlapping or invalid fresh ASR timestamps')
            end = word['end']
    analysis = stage.audit.evaluate(episode, timeline, duration, quiet, first, second)
    after_check = stage.verify_whole_audit(batch, binding_path, turn_review, whole_audit, selection, editorial, repos)
    if prior != after_check or before != snapshot():
        raise ValueError('Input or model changed during live verification')
    return {'diagnosticPassed': True, 'releaseApproved': False, 'audioSha256': prior['audioSha256'],
            'freshWholeAudioAnalysis': analysis, 'inputAndModelSha256': before,
            'humanListeningReview': False,
            'limitations': 'Model origin and reviewer identity are not authenticated; ASR and silence analysis are imperfect. No release is approved.'}


def verify_provenance(fleet_work, task_id, preparation, selection, pins_path, binding_path, batch, repos=stage.review.REPOS):
    """Rebuild the actual ledger binding; never infer it from claimed hashes."""
    pins, declared = stage.read(pins_path), stage.read(binding_path)
    rebuilt = binding_builder.build(fleet_work, task_id, preparation, selection, pins, repos)
    if rebuilt != declared or rebuilt.get('releaseApproved') is not False:
        raise ValueError('Binding does not match rebuilt fleet provenance')
    order = stage.read(Path(fleet_work) / 'order.json')
    tasks = [x for x in order['tasks'] if x.get('id') == task_id]
    if len(tasks) != 1 or Path(tasks[0]['batchFolder']).resolve() != Path(batch).resolve():
        raise ValueError('Fleet task does not identify this batch')
    return rebuilt


def verify_model_baseline(path, expected_sha, model_dirs=(WHISPER, PARAKEET)):
    """An operator-pinned local snapshot, not an authenticated model origin."""
    if not re.fullmatch(r'[0-9a-f]{64}', str(expected_sha)) or stage.digest(path) != expected_sha:
        raise ValueError('Model baseline file hash mismatch')
    value = stage.read(path)
    if (value.get('schema') != 'local-model-fingerprint-v1' or
            value.get('originAuthenticated') is not False or value.get('files') != fingerprint([], model_dirs)):
        raise ValueError('Local model files do not match configured baseline')
    return value


def write_candidate(output, batch, provenance, result, model_baseline_sha, binding_path, repos=stage.review.REPOS):
    """Write only a private, non-adopted candidate after the caller's real checks."""
    output, batch = Path(output), Path(batch)
    mapping = stage.read(batch / 'mapping.json')[0]
    episode = stage.read(batch / 'episode.json')
    key, source = mapping['key'], mapping['sourceFile']
    if not isinstance(key, str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,59}', key):
        raise ValueError('Unsafe lesson key')
    sources = [stage.editorial.prepare.checked_path(repo, source, 'learning-paths') for repo in repos]
    source_bytes = [p.read_bytes() for p in sources]
    if (len(sources) != 2 or source_bytes[0] != source_bytes[1] or
            hashlib.sha256(source_bytes[0]).hexdigest() != provenance.get('sourceSha256') or
            any(json.loads(data).get('podcast') for data in source_bytes)):
        raise ValueError('Lesson source changed or already has a podcast')
    audio_bytes = (batch / 'original.mp3').read_bytes()
    audio_sha = hashlib.sha256(audio_bytes).hexdigest()
    if audio_sha != result.get('audioSha256') or not audio_bytes:
        raise ValueError('Candidate audio changed')
    duration = len(fleet.samples(batch / 'original.mp3')) / 16000
    if duration <= 0: raise ValueError('Empty candidate audio')
    prefix = 'lernweg-' + hashlib.sha256(source.encode()).hexdigest()[:8] + '-' + key + '-de-q' + audio_sha[:10]
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,99}', prefix): raise ValueError('Unsafe candidate name')
    metadata = {'src': '/learning-audio/' + prefix + '.mp3', 'language': 'de', 'filename': key + '.mp3',
                'transcript': '/learning-audio/' + prefix + '.txt', 'durationSeconds': duration}
    transcript = [mapping['title'], '', 'KI-generiertes Hörskript zum Lernpfad.', '']
    for turn in episode['turns']:
        if turn['type'] == 'speech' and turn.get('speaker') in ('host', 'guest'):
            transcript.extend([('Stimme 1: ' if turn['speaker'] == 'host' else 'Stimme 2: ') + turn['text'], ''])
        elif turn == {'type': 'pause', 'duration_ms': 2000}:
            transcript.extend(['[Denkpause: 2 Sekunden]', ''])
        else:
            raise ValueError('Unexpected transcript turn')
    transcript_bytes = '\n'.join(transcript).encode('utf-8')
    before = '  "screens": ['
    after = '  "podcast": ' + json.dumps(metadata, ensure_ascii=False, indent=2).replace('\n', '\n  ') + ',\n' + before
    patch = ['*** Begin Patch']
    for source_path, value in zip(sources, source_bytes):
        if value.decode('utf-8').count(before) != 1:
            raise ValueError('Unexpected lesson format for patch proposal')
        patch.extend(['*** Update File: ' + str(source_path), '@@', '-' + before,
                      *['+' + line for line in after.splitlines()]])
    patch.append('*** End Patch')
    patch_bytes = ('\n'.join(patch) + '\n').encode('utf-8')
    artifacts = {prefix + '.mp3': audio_bytes, prefix + '.txt': transcript_bytes, 'metadata.patch': patch_bytes}
    os.mkdir(output, 0o700)
    for name, data in artifacts.items():
        fd = os.open(output / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as stream: stream.write(data)
    record = {'schema': 'new-lesson-private-candidate-v1', 'lessonId': provenance['lessonId'],
              'taskId': provenance['taskId'], 'sourceFile': source, 'sourceSha256': provenance['sourceSha256'],
              'scriptSha256': provenance['scriptSha256'], 'bindingSha256': stage.digest(binding_path),
              'selectionSha256': provenance['selectionSha256'], 'reviewArtifactSha256': provenance['reviewArtifactSha256'],
              'modelBaselineSha256': model_baseline_sha, 'metadata': metadata,
              'artifacts': {name: hashlib.sha256(data).hexdigest() for name, data in artifacts.items()},
              'freshWholeAudioAnalysis': result['freshWholeAudioAnalysis'], 'releaseApproved': False,
              'humanListeningReview': False, 'publicFilesWritten': False, 'metadataApplied': False,
              'limitations': 'Private candidate only; model origin and reviewer identity are not authenticated; no human listening review.'}
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('batch', type=Path)
    for arg in ('binding', 'turn-review', 'whole-audit', 'selection', 'editorial'):
        parser.add_argument('--' + arg, type=Path, required=True)
    parser.add_argument('--fleet-work', type=Path, required=True)
    parser.add_argument('--task-id', required=True)
    parser.add_argument('--pins', type=Path, required=True)
    parser.add_argument('--model-baseline', type=Path, required=True)
    parser.add_argument('--model-baseline-sha256', required=True)
    parser.add_argument('--output', type=Path, required=True, help='New private candidate directory; never published')
    args = parser.parse_args()
    evidence = [args.batch, args.binding, args.turn_review, args.whole_audit, args.selection, args.editorial,
                args.fleet_work, args.pins, args.model_baseline]
    if any(not p.exists() or p.is_symlink() or not p.resolve().is_relative_to(PRIVATE.resolve()) for p in evidence):
        raise ValueError('All inputs must be in private production storage')
    for p in (args.binding, args.turn_review, args.whole_audit, args.selection, args.editorial, args.pins, args.model_baseline):
        if not p.is_file() or p.stat().st_mode & 0o077 or p.parent.stat().st_mode & 0o077:
            raise ValueError('Evidence files and parent directories must be private')
    output = args.output.absolute()
    if (output.exists() or output.is_symlink() or not output.resolve().is_relative_to(PRIVATE.resolve()) or
            not output.parent.is_dir() or output.parent.stat().st_mode & 0o077 or
            output.resolve().is_relative_to(args.fleet_work.resolve())):
        raise ValueError('Output must be a new private directory outside fleet work')
    if not (WHISPER / 'model.bin').is_file() or not (PARAKEET / 'encoder-model.int8.onnx').is_file():
        raise ValueError('Fixed local models must already exist')
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['TRANSFORMERS_OFFLINE'] = '1'
    for name in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'): os.environ[name] = '2'
    with open(PRIVATE / '.fleet-retake-review.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        preparation = args.batch.parent / 'preparation.json'
        provenance = verify_provenance(args.fleet_work, args.task_id, preparation, args.selection, args.pins, args.binding, args.batch)
        verify_model_baseline(args.model_baseline, args.model_baseline_sha256)
        binding = stage.read(args.binding)
        paths = list(stage.review.input_paths(args.batch, binding).values())
        paths += [args.batch.parent / 'preparation.json', args.binding, args.turn_review, args.whole_audit, args.selection, args.editorial]
        _, timeline = stage.review.validate(args.batch, binding)
        paths += [args.turn_review.parent / ('turn-%04d.wav' % t['turn']) for t in timeline]
        mapping = stage.read(args.batch / 'mapping.json')[0]
        paths += [repo / mapping[k] for repo in stage.review.REPOS for k in ('sourceFile', 'script')]
        scope = registry_scope(provenance, stage.review.REPOS)
        paths += registry_evidence_paths(scope, stage.review.REPOS)
        taskdir = args.fleet_work / 'tasks' / args.task_id
        pinned_order = stage.read(args.pins)
        paths += [args.pins, args.model_baseline, *order_evidence_paths(args.fleet_work, pinned_order), taskdir / 'receipt.local.json',
                  taskdir / 'materialization.local.json']
        snapshot = lambda: checked_fingerprint(paths, (WHISPER, PARAKEET), args.fleet_work, pinned_order, scope)
        initial = snapshot()
        from faster_whisper import WhisperModel
        whisper = WhisperModel(str(WHISPER), device='cpu', compute_type='int8', cpu_threads=2, local_files_only=True)
        para = fleet.asr.build_model(PARAKEET, 2)
        if initial != snapshot():
            raise ValueError('Input or model changed while loading')
        def recognize(audio):
            first, second, _, _ = fleet.recognize(whisper, para, audio)
            return first, second
        result = diagnose(args.batch, args.binding, args.turn_review, args.whole_audit, args.selection, args.editorial,
                          recognize, snapshot)
        if verify_provenance(args.fleet_work, args.task_id, preparation, args.selection, args.pins, args.binding, args.batch) != provenance:
            raise ValueError('Fleet provenance changed during inference')
        verify_model_baseline(args.model_baseline, args.model_baseline_sha256)
        if initial != snapshot():
            raise ValueError('Input or model changed before proposal')
        candidate = write_candidate(output, args.batch, provenance, result, args.model_baseline_sha256, args.binding)
        candidate['segmentReviewSha256'] = stage.digest(args.turn_review)
        candidate['wholeAuditSha256'] = stage.digest(args.whole_audit)
        candidate['diagnosticPassed'] = True
        if (verify_provenance(args.fleet_work, args.task_id, preparation, args.selection, args.pins, args.binding, args.batch) != provenance or
                initial != snapshot() or
                any(stage.digest(output / name) != expected for name, expected in candidate['artifacts'].items())):
            raise ValueError('Input changed during candidate creation; candidate must not be adopted')
        fd = os.open(output / 'candidate.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as stream: json.dump(candidate, stream, ensure_ascii=False, indent=2)
        print(json.dumps({'candidate': str(output), 'audioSha256': result['audioSha256'],
                          'releaseApproved': candidate['releaseApproved']}))


if __name__ == '__main__':
    main()
