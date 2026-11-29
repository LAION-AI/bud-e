"""Source-bound, exact-text short retakes for the two-server production fleet."""
import argparse
import hashlib
import json
from pathlib import Path
import re

ROOT = Path('/mnt/md3/spirit/bude-podcast-production')


def chunks(text):
    atoms = re.split(r'(?<=[.!?])\s+(?=[A-ZÄÖÜ])', text)
    result = []
    for atom in atoms:
        if result and (len(result[-1].split()) < 8 or len(atom.split()) < 7):
            result[-1] += ' ' + atom
        else:
            result.append(atom)
    if ' '.join(result) != text or any(not 7 <= len(t.split()) <= 45 or len(t) > 600 for t in result):
        raise ValueError('Cannot split into safe exact-text retakes')
    return result


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name + '.pending')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2))
    temporary.chmod(0o600)
    temporary.replace(path)


def prepare(inventory, indices, folder, revisions=None):
    folder = folder.resolve()
    if not folder.is_relative_to(ROOT) or folder == ROOT or folder.exists():
        raise ValueError('Use a new dedicated private batch directory')
    if len(set(indices)) != len(indices) or any(i < 0 for i in indices):
        raise ValueError('Select exact unique nonnegative inventory indices')
    data = json.loads(inventory.read_text())
    lessons = {l['id']: l for l in data['lessons']}
    turns, mappings = [], []
    for index in indices:
        entry = data['entries'][index]
        lesson = lessons[entry['lesson']]
        original = lesson['episode']['turns'][entry['turn']]
        if entry['text'] != original['text']:
            raise ValueError('Existing script revision requires its own explicit revision plan')
        revision = (revisions or {}).get(index)
        replacement = entry['text']
        if revision:
            if (revision.get('approved') is not True or revision.get('originalIdentity') != entry['identity']
                    or revision.get('beforeText') != entry['text'] or not revision.get('afterText')
                    or not revision.get('reason')):
                raise ValueError('Revision must be approved and bound to the exact original')
            replacement = revision['afterText']
        first = len(turns)
        for text in chunks(replacement):
            turns.append({**original, 'text': text, 'pause_after_ms': 400})
        mappings.append({**lesson['mapping'], 'key': 'fleet-retake-' + str(index), 'kind': 'retake',
                         'firstTurn': first, 'endTurn': len(turns), 'originalInventoryIndex': index,
                         'originalLesson': entry['lesson'], 'originalIdentity': entry['identity'],
                         'replacementText': replacement,
                         **({'editorialRevision': revision} if revision else {}),
                         'inventorySha256': hashlib.sha256(inventory.read_bytes()).hexdigest()})
        turns.append({'type': 'pause', 'duration_ms': 500})
    seed = int(hashlib.sha256(','.join(map(str, indices)).encode()).hexdigest()[:7], 16)
    episode = {'version': '1.0', 'title': 'Geprüfte kurze Lernpodcast-Neuaufnahmen', 'language': 'de',
               'speakers': {'host': 'reference_s1', 'guest': 'reference_s2'},
               'options': {'best_of': 8, 'temperature': 1, 'cfg': 2.5, 'seed': seed}, 'turns': turns}
    save(folder / 'episode.json', episode)
    save(folder / 'mapping.json', mappings)
    return {'batchFolder': str(folder), 'episodeSha256': hashlib.sha256((folder / 'episode.json').read_bytes()).hexdigest(),
            'indices': indices, 'speechWords': sum(len(t.get('text', '').split()) for t in turns)}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--inventory', type=Path, default=ROOT / 'audio-cleanup-20261115/inventory.json')
    p.add_argument('--indices', required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--revisions', type=Path)
    args = p.parse_args()
    revisions = {}
    if args.revisions:
        plan = json.loads(args.revisions.read_text())
        for revision in plan['revisions'] + ([plan['conditionalCanaryFallback']] if plan.get('conditionalCanaryFallback') else []):
            revisions[revision['inventoryIndex']] = revision
    print(json.dumps(prepare(args.inventory, [int(n) for n in args.indices.split(',')], args.output, revisions)))
