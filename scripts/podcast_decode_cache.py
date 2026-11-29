"""Bounded per-preflight PCM cache, keyed by actual source file bytes.

Decoding is pure, identical 16 kHz mono f32 PCM in every supplied reviewer.
All provenance/ASR/hash checks still run. No cache survives the current check.
"""
from contextlib import contextmanager
import hashlib


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''): h.update(block)
    return h.hexdigest()


@contextmanager
def source_decoders(modules, maximum_bytes=128 * 1024 * 1024):
    modules = list({id(module): module for module in modules}.values())
    originals = [(module, module.samples) for module in modules]
    decoded = {}; bytes_used = 0

    def wrapper(original):
        def samples(path):
            nonlocal bytes_used
            sha = digest(path)
            if sha in decoded: return decoded[sha]
            value = original(path)
            if digest(path) != sha: raise ValueError('Source audio changed during PCM decoding')
            if hasattr(value, 'flags'): value.flags.writeable = False
            size = getattr(value, 'nbytes', len(value) * 4)
            if size <= maximum_bytes:
                if bytes_used + size > maximum_bytes:
                    decoded.clear(); bytes_used = 0
                decoded[sha] = value; bytes_used += size
            return value
        return samples

    try:
        for module, original in originals: module.samples = wrapper(original)
        yield
    finally:
        for module, original in originals: module.samples = original


def cache_preflight(function, modules):
    from functools import wraps
    @wraps(function)
    def checked(*args, **kwargs):
        with source_decoders(modules): return function(*args, **kwargs)
    return checked
