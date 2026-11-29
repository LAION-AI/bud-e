"""Prepare explicit, source-bound retakes. Never submits or publishes.

PODCAST_SERIES=grundbildung python scripts/prepare-podcast-retakes.py PLAN OUTPUT
PLAN contains original batch/turn and replacement speech chunks. The already
edited authored script must match the full replacement text exactly.
"""
import argparse
import hashlib
import json
from pathlib import Path

from learning_podcast_config import CONFIG, REPO, WORK


def prepare(plan_path, output):
    plan = json.loads(Path(plan_path).read_text())
    output = Path(output).resolve()
    if not output.is_relative_to(WORK.resolve()) or output == WORK.resolve():
        raise RuntimeError('Keep retakes in a separate private directory in this series')
    folder = output / 'batch-1'
    if folder.exists():
        raise RuntimeError('Never overwrite an existing retake')
    turns, mappings = [], []
    for item in plan:
        batch, number = item['batch'], item['turn']
        parent = WORK / f'batch-{batch}'
        original = json.loads((parent / 'episode.json').read_text())['turns'][number]
        review = json.loads((parent / f'review-{number:04}.json').read_text())
        mapping = next(m for m in json.loads((parent / 'mapping.json').read_text())
                       if m['firstTurn'] <= number < m['endTurn'])
        if (parent / mapping['key'] / 'release.json').exists():
            raise RuntimeError('Do not replace a published recording with this helper')
        chunks = item['chunks']
        if not chunks or any(not 7 <= len(t.split()) <= 45 or len(t) > 600 for t in chunks):
            raise RuntimeError('Retake chunks must be short, complete speech')
        text = ' '.join(chunks)
        if not 8 <= len(text.split()) <= 45 or len(text) > 600:
            raise RuntimeError('Full replacement must fit a single original contribution')
        authored = json.loads((REPO / mapping['script']).read_text())
        speech_before = sum(t['type'] == 'speech' for t in
                            json.loads((parent / 'episode.json').read_text())['turns'][mapping['firstTurn']:number])
        if authored['turns'][speech_before] != text:
            raise RuntimeError('Explicit authored script revision must precede retake')
        start = len(turns)
        for chunk in chunks:
            turns.append({**original, 'text': chunk, 'pause_after_ms': 400})
        mappings.append({**mapping, 'key': f'retake-b{batch}-t{number}',
                         'title': f'Neuaufnahme: {mapping["title"]}, Beitrag {number}',
                         'kind': 'retake', 'firstTurn': start, 'endTurn': len(turns),
                         'originalBatch': batch, 'originalTurn': number,
                         'originalIdentity': review['identity'], 'replacementText': text})
        turns.append({'type': 'pause', 'duration_ms': 500})
    episode = {'version': '1.0', 'title': CONFIG['title'] + ' – geprüfte Neuaufnahmen',
               'language': 'de', 'speakers': {'host': 'reference_s1', 'guest': 'reference_s2'},
               'options': {'best_of': 8, 'temperature': 1, 'cfg': 2.5, 'seed': 7111}, 'turns': turns}
    folder.mkdir(parents=True, mode=0o700)
    for name, value in [('episode.json', episode), ('mapping.json', mappings)]:
        path = folder / name
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2))
        path.chmod(0o600)
    print(json.dumps({'retakes': len(mappings), 'speechTurns': sum(t['type'] == 'speech' for t in turns),
                      'bestOf': 8, 'prepared': True}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan')
    parser.add_argument('output')
    args = parser.parse_args()
    prepare(args.plan, args.output)
