"""Prepare only uncovered failed original turns; append unique Fleet jobs.

No new speech text, editorial revision, API calls, job tokens or rate resets.
Existing queued/completed retakes covering a source turn are never duplicated.
Fleet alone submits the appended task under its existing admission limits.
"""
import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile

import podcast_lesson_cache as cache

HERE = Path(__file__).resolve().parent


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module); return module


qa = load('exact_retake_queue_qa', 'watch-new-lesson-qa.py')
prepare = load('exact_retake_queue_prepare', 'prepare-new-lesson-retakes.py')


def read(path): return json.loads(Path(path).read_bytes())


def encoded(value): return json.dumps(value, ensure_ascii=False, indent=2).encode()


def append_task_bytes(original, task):
    """Retain preexisting server/task bytes and the original closing suffix."""
    text = original.decode(); marker = '"tasks": ['
    if text.count(marker) != 1:
        raise ValueError('Ambiguous task array')
    pos = text.index(marker) + len(marker); decoder = json.JSONDecoder(); last_end = None; count = 0
    while True:
        while pos < len(text) and text[pos].isspace(): pos += 1
        if text[pos] == ']': break
        if count:
            if text[pos] != ',': raise ValueError('Invalid task separator')
            pos += 1
            while text[pos].isspace(): pos += 1
        _, pos = decoder.raw_decode(text, pos); last_end = pos; count += 1
    if not count:
        raise ValueError('Unexpected empty production order')
    addition = ',\n    ' + json.dumps(task, ensure_ascii=False, indent=2).replace('\n', '\n    ')
    result = (text[:last_end] + addition + text[last_end:]).encode()
    before, after = json.loads(original), json.loads(result)
    if after != {**before, 'tasks': [*before['tasks'], task]}:
        raise ValueError('Append changed an existing order field')
    return result


def replace_exact(path, expected, updated):
    if path.read_bytes() != expected:
        raise ValueError('Order changed before exact append')
    fd, temporary = tempfile.mkstemp(prefix='.order-append-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(updated); stream.flush(); os.fsync(stream.fileno())
        if path.read_bytes() != expected:
            raise ValueError('Order changed during exact append')
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try: os.fsync(directory)
        finally: os.close(directory)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


def queue(work, state_path, output_parent):
    state = read(state_path); evidence = state['evidence']; source_id = evidence['taskId']
    binding_path = Path(evidence['binding']); segment_path = Path(state['reviewPath'])
    if cache.digest(segment_path) != state['reviewSha256']:
        raise ValueError('Original review changed')
    original_binding = read(binding_path); segment = read(segment_path)
    if segment.get('binding') != original_binding or segment.get('bindingSha256') != cache.digest(binding_path):
        raise ValueError('Original review is not source bound')
    with open(work / '.order-append.lock', 'a') as lock:
        # Producer's lifetime .fleet.lock prevents duplicate producer clients;
        # order updates are additive atomic configuration changes, not producer
        # clients. All automatic append writers share this separate writer lock.
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        original_bytes = (work / 'order.json').read_bytes(); order = json.loads(original_bytes)
        qa.binding.fleet.validate_order(order)
        source = next(t for t in order['tasks'] if t['id'] == source_id and t['kind'] == 'lesson')
        batch = Path(source['batchFolder']); covered = set()
        report = read(batch / 'report.json')
        if report.get('voice_conversion') and segment.get('timelineResolution') is None:
            return {'phase': 'held-source-timeline-mismatch', 'sourceTaskId': source_id, 'submittedDirectly': False,
                    'reason': 'Post-conversion audio needs fresh processing-aware source QA before choosing retakes.'}
        source_rows = {row['turn']: row for row in segment['turns']}
        for task in order['tasks']:
            if task.get('reviewKind') != 'lesson-turn-retake':
                continue
            folder = Path(task['batchFolder']); provenance = read(folder / 'provenance.json')
            if provenance.get('sourceTaskId') != source_id:
                continue
            for mapping in read(folder / 'mapping.json'):
                row = source_rows.get(mapping.get('sourceTurn'))
                if row and mapping.get('sourceClipSha256') == row.get('clipSha256') and mapping.get('beforeText') == row.get('text'):
                    covered.add(mapping['sourceTurn'])
        failed = [row['turn'] for row in segment['turns'] if row.get('passed') is False and row['turn'] not in covered]
        if not failed:
            return {'phase': 'no-uncovered-failed-turns', 'submittedDirectly': False, 'sourceTaskId': source_id}
        directory = output_parent / source_id / ('source-exact-' + state['reviewSha256'])
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        selection_path = directory / 'selection.json'
        selection = {'turns': [{'turn': turn} for turn in failed],
                     'reason': 'Uncovered source-bound dual-ASR discrepancies; retain the authored speech text exactly.'}
        cache.immutable(selection_path, selection)
        episode, mapping, provenance = prepare.build(batch, binding_path, segment_path, selection_path, work, source_id,
                                                     Path(evidence['pins']), Path(evidence['selection']))
        audio_episode_sha = hashlib.sha256(encoded(episode)).hexdigest()
        duplicates = [task for task in order['tasks'] if task['episodeSha256'] == audio_episode_sha]
        if duplicates:
            return {'phase': 'existing-identical-episode', 'taskId': duplicates[0]['id'], 'sourceTaskId': source_id,
                    'submittedDirectly': False}
        task_id = 'lesson-retake-auto-' + audio_episode_sha[:40]
        folder = directory / 'batch'
        folder.mkdir(mode=0o700, exist_ok=True)
        cache.immutable(folder / 'episode.json', episode); cache.immutable(folder / 'mapping.json', mapping)
        provenance.update(episodeSha256=cache.digest(folder / 'episode.json'), mappingSha256=cache.digest(folder / 'mapping.json'))
        cache.immutable(folder / 'provenance.json', provenance)
        if provenance['episodeSha256'] != audio_episode_sha:
            raise ValueError('Prepared episode byte digest differs')
        task = {'id': task_id, 'kind': 'retake', 'reviewKind': 'lesson-turn-retake',
                'batchFolder': str(folder), 'episodeSha256': audio_episode_sha}
        updated = append_task_bytes(original_bytes, task)
        qa.binding.fleet.validate_order(json.loads(updated))
        before_order_sha = hashlib.sha256(original_bytes).hexdigest()
        cache.immutable(directory / ('append-intent-' + before_order_sha + '.json'), {'schema': 'source-exact-retake-append-v1',
                        'sourceTaskId': source_id, 'sourceReviewSha256': state['reviewSha256'], 'failedSourceTurns': failed,
                        'beforeOrderSha256': before_order_sha,
                        'afterOrderSha256': hashlib.sha256(updated).hexdigest(), 'task': task, 'submittedDirectly': False})
        replace_exact(work / 'order.json', original_bytes, updated)
        return {'phase': 'queued-source-exact-retake', 'taskId': task_id, 'sourceTaskId': source_id,
                'sourceTurns': failed, 'speechChunks': len(episode['turns']), 'submittedDirectly': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('work', 'state', 'output-parent'): parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args(); os.umask(0o077)
    for path in (args.work, args.state, args.output_parent):
        if path.is_symlink() or not path.exists() or not path.resolve().is_relative_to(qa.PRIVATE) or path.stat().st_mode & 0o077:
            parser.error('Private production input paths required')
    if args.output_parent.resolve().is_relative_to(args.work.resolve()):
        parser.error('Retake preparation must be outside Fleet input ledger')
    print(json.dumps(queue(args.work, args.state, args.output_parent)), flush=True)


if __name__ == '__main__': main()
