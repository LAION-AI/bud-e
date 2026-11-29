"""Private immutable per-turn QA caches; never confer a release decision.

The cache key includes raw inputs, local model bytes, ASR windowing and every
recognition/normalization helper. Interrupted turns are rerun; completed turns
are reused only after their clip and evidence hashes have been checked.
"""
import hashlib
import json
import os
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent
HELPERS = ('podcast_lesson_cache.py', 'podcast-parakeet-asr.py',
           'lesson_audio_timeline.py',
           'podcast_audio_cleanup.py', 'review-learning-podcasts.py',
           'review-fleet-podcasts.py', 'review-new-lesson-fleet.py',
           'review-new-lesson-retakes.py', 'prepare-new-lesson-retakes.py')


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def fingerprint(inputs, model_dirs=(), context=None):
    files = {str(p): digest(p) for p in inputs}
    helpers = {name: digest(HERE / name) for name in HELPERS}
    models = {}
    for directory in model_dirs:
        paths = sorted(p for p in Path(directory).rglob('*') if p.is_file())
        if not paths:
            raise ValueError('Missing local model')
        models.update({str(p): digest(p) for p in paths})
    value = {'schema': 'lesson-turn-cache-key-v1', 'inputs': files,
             'helpers': helpers, 'models': models, 'context': context}
    encoded = json.dumps(value, sort_keys=True, separators=(',', ':')).encode()
    return hashlib.sha256(encoded).hexdigest(), value


def immutable(path, value):
    path = Path(path)
    if path.is_symlink():
        raise ValueError('Unsafe cache file')
    if path.exists():
        if json.loads(path.read_bytes()) != value:
            raise ValueError('Cached evidence changed')
        return
    data = json.dumps(value, ensure_ascii=False, indent=2).encode()
    fd, temporary = tempfile.mkstemp(prefix='.evidence-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        # Link is create-only: a partial write is never a completed proof.
        os.link(temporary, path)
    finally:
        os.unlink(temporary)


def directory(parent, key, identity, resume):
    parent = Path(parent)
    parent.mkdir(mode=0o700, exist_ok=True)
    out = parent / ('review-resume-' + key) if resume else Path(tempfile.mkdtemp(prefix='review-', dir=parent))
    if out.is_symlink():
        raise ValueError('Unsafe cache directory')
    out.mkdir(mode=0o700, exist_ok=True)
    immutable(out / 'cache-key.json', identity)
    return out


def turn(out, number, key):
    proof = Path(out) / ('turn-%04d-cache.json' % number)
    if proof.is_symlink():
        raise ValueError('Unsafe turn proof')
    if not proof.exists():
        return None
    value = json.loads(proof.read_bytes())
    clip = Path(out) / ('turn-%04d.wav' % number)
    if (value.get('cacheKey') != key or value.get('turn') != number or
            clip.is_symlink() or not clip.is_file() or digest(clip) != value.get('clipSha256')):
        raise ValueError('Cached turn or clip changed')
    return value['row']


def save_turn(out, number, key, row):
    clip = Path(out) / ('turn-%04d.wav' % number)
    if digest(clip) != row.get('clipSha256'):
        raise ValueError('Turn clip changed')
    immutable(Path(out) / ('turn-%04d-cache.json' % number),
              {'cacheKey': key, 'turn': number, 'clipSha256': row['clipSha256'], 'row': row})
