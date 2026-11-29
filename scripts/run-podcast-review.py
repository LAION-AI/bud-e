"""Run unchanged ASR reviewers with JSON-correct immutable storage.

This is deliberately a storage adapter, outside recognition HELPERS. The
original recognizer code, input/model fingerprints, clips and proof hashes
remain unchanged, so completed ASR need not be recomputed after this repair.
All original provenance, audio and model checks still run before and after.
"""
import importlib.util
import json
from pathlib import Path
import sys

import podcast_lesson_cache as cache
import podcast_review_storage as storage

HERE = Path(__file__).resolve().parent
REVIEWERS = {'original': 'review-new-lesson-fleet.py', 'retake': 'review-new-lesson-retakes.py'}


def load_reviewer(kind):
    path = HERE / REVIEWERS[kind]
    spec = importlib.util.spec_from_file_location('json_storage_' + kind + '_review', path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def run(kind, arguments):
    if kind not in REVIEWERS: raise ValueError('Unknown podcast review kind')
    reviewer = load_reviewer(kind)
    previous_writer, previous_argv = cache.immutable, sys.argv
    try:
        cache.immutable = storage.immutable
        sys.argv = [str(HERE / REVIEWERS[kind]), *arguments]
        print(json.dumps({'progress': 'review-storage-ready', 'protocol': storage.PROTOCOL}), flush=True)
        reviewer.main()
    finally:
        cache.immutable, sys.argv = previous_writer, previous_argv


if __name__ == '__main__':
    if len(sys.argv) < 2 or sys.argv[1] not in REVIEWERS:
        raise SystemExit('Usage: run-podcast-review.py original|retake [original reviewer arguments]')
    run(sys.argv[1], sys.argv[2:])
