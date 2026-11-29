"""Strict JSON storage adapter for legacy, immutable review evidence.

JSON arrays may be Python tuples before writing and lists after reading.
Compare JSON values, not Python container types. Never rewrite an existing
proof, accept changed values, or change recognition/cache fingerprints.
"""
import json
import os
from pathlib import Path
import tempfile

PROTOCOL = 'immutable-json-values-v1'


class CacheEvidenceConflict(ValueError):
    """Actual evidence differs; retrying unchanged inputs cannot repair it."""


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def read_json(data):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result: raise CacheEvidenceConflict('Duplicate key in saved review evidence')
            result[key] = value
        return result
    def invalid(value): raise CacheEvidenceConflict('Non-finite value in saved review evidence')
    return json.loads(data, object_pairs_hook=pairs, parse_constant=invalid)


def immutable(path, value):
    path = Path(path)
    expected = canonical(value)

    def existing():
        if path.is_symlink(): raise CacheEvidenceConflict('Saved review evidence is a symlink')
        try: actual = canonical(read_json(path.read_bytes()))
        except (json.JSONDecodeError, UnicodeError) as error:
            raise CacheEvidenceConflict('Saved review evidence is unreadable: ' + path.name) from error
        if actual != expected:
            raise CacheEvidenceConflict('Saved review evidence contains different JSON values: ' + path.name)

    if path.is_symlink(): raise CacheEvidenceConflict('Saved review evidence is a symlink')
    if path.exists():
        existing(); return
    # Preserve the legacy pretty-printed format for newly completed proofs.
    data = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False).encode()
    fd, temporary = tempfile.mkstemp(prefix='.evidence-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        try: os.link(temporary, path)
        except FileExistsError: existing()
    finally:
        os.unlink(temporary)
