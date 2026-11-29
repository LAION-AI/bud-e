"""Validate an independently supplied editorial review record, never create one.

The record is a declaration, not proof of reviewer identity or actual review.
No result from this module is an audio, staging, or publication approval.
"""
import hashlib
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('editorial_prepare', HERE / 'prepare-podcast-new-batches.py')
prepare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepare)

CHECKS = ('facts', 'exerciseCoverage', 'safety', 'numbers', 'negation')


def verify(selection, artifact, repos=prepare.REPOS):
    """Check hashes, declared independence and coverage; no authenticity claim."""
    if not isinstance(selection, dict) or not isinstance(artifact, dict):
        raise ValueError('Selection and review must be objects')
    if (len(repos) != 2 or repos[0].resolve() == repos[1].resolve() or
            selection.get('language') != 'de' or selection.get('bestOf') != 8):
        raise ValueError('Two repositories and German Best-of-8 selection required')
    paths = selection.get('paths')
    if not isinstance(paths, list) or not paths or selection.get('requested') != len(paths):
        raise ValueError('Invalid explicit selection')
    ids = [row.get('id') if isinstance(row, dict) else None for row in paths]
    if any(not isinstance(x, str) or not x for x in ids) or len(set(ids)) != len(ids):
        raise ValueError('Invalid or duplicate selection IDs')
    ident = artifact.get('id')
    if not isinstance(ident, str) or ident not in ids:
        raise ValueError('Review ID is not in selection')
    chosen = paths[ids.index(ident)]
    if artifact.get('version') != 1 or type(artifact.get('version')) is not int:
        raise ValueError('Unsupported review schema')
    author, reviewer = artifact.get('authorId'), artifact.get('reviewerId')
    if (not isinstance(author, str) or not author.strip() or not isinstance(reviewer, str) or not reviewer.strip()
            or len(author) > 200 or len(reviewer) > 200 or author.strip().casefold() == reviewer.strip().casefold()
            or artifact.get('independentReview') is not True):
        raise ValueError('Separate author and reviewer declarations required')
    if artifact.get('approved') is not True or not isinstance(artifact.get('checks'), dict):
        raise ValueError('Explicit editorial approval and checks required')
    if any(artifact['checks'].get(key) is not True for key in CHECKS):
        raise ValueError('All editorial checks must be explicitly confirmed')
    record, _ = prepare.registry_entry(repos, ident)
    source = record.get('source')
    script = record.get('script') or record.get('plannedScript')
    if artifact.get('source') != source or artifact.get('script') != script:
        raise ValueError('Review paths differ from registry')
    for path, tree, field in ((source, 'learning-paths', 'sourceSha256'),
                              (script, 'podcast-scripts', 'scriptSha256')):
        files = [prepare.checked_path(repo, path, tree).read_bytes() for repo in repos]
        if files[0] != files[1]:
            raise ValueError('Repository files differ')
        value = hashlib.sha256(files[0]).hexdigest()
        if chosen.get(field) != value or artifact.get(field) != value:
            raise ValueError('Selection or editorial hash does not match files')
    return {'id': ident, 'sourceSha256': artifact['sourceSha256'], 'scriptSha256': artifact['scriptSha256'],
            'reviewerId': reviewer.strip(), 'authorId': author.strip(),
            'limitations': 'Review and identities are asserted, not authenticated; no audio or publication approval.'}


def verify_files(selection_path, artifact_path, repos=prepare.REPOS):
    """Also return exact artifact hashes for a future provenance chain."""
    selection_bytes = Path(selection_path).read_bytes()
    artifact_bytes = Path(artifact_path).read_bytes()
    result = verify(json.loads(selection_bytes), json.loads(artifact_bytes), repos)
    return {**result, 'selectionSha256': hashlib.sha256(selection_bytes).hexdigest(),
            'reviewArtifactSha256': hashlib.sha256(artifact_bytes).hexdigest()}
