"""Prepare private lesson copies for authoring only; no scripts or jobs.

Selection: {language:"de", groups:[{name:"...", ids:["subject/module/key"]}]}.
The existing live 50-path gate must pass. Prepared copies and instructions are
draft work only: independent editorial and audio QA remain mandatory.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('author_prepare_core', HERE / 'prepare-podcast-new-batches.py')
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)

INSTRUCTIONS = '''Auftrag: Für jeden bereitgestellten Lernpfad später einen eigenständigen deutschen Hörskript-Entwurf mit zwei Stimmen verfassen. Dieses Verzeichnis enthält ausschließlich Arbeitsgrundlagen; es ist weder eine redaktionelle Freigabe noch ein Auftrag zur Synthese oder Veröffentlichung.

Lies den gesamten jeweiligen Lernpfad einschließlich aller Screens, Aufgaben und Musterlösungen. Gib die fachlichen Inhalte und Voraussetzungen wahrheitsgetreu, altersgerecht und nachvollziehbar wieder; Zahlen, Einheiten, Beispiele, Negationen und Sicherheitshinweise müssen stimmen. Vereinfache nicht so, dass Aussagen falsch oder Übungen unbeantwortbar werden. Decke sämtliche Screens und die Aufgaben zum Ergänzen, Vergleichen und Reflektieren inhaltlich ab, ohne unbegründete Inhalte zu erfinden. Wo Angaben unsicher, widersprüchlich oder nicht belastbar sind, dokumentiere dies gesondert und erfinde keine Sicherheit.

Gestalte ein lebendiges, gut verständliches Gespräch zweier Gastgeber mit echten Erklärungen und sinnvollen Denkpausen. Vorgaben der Batch-Vorbereitung: 20 bis 100 Sprechbeiträge mit jeweils 8 bis 45 Wörtern und höchstens 600 Zeichen; mindestens zwei gültige unterschiedliche Denkpausenpositionen. Die Coverage-Deklaration nennt die deutschen Titel aller Screens in Reihenfolge sowie cloze, compare und reflect. Der Entwurf muss zur registrierten Quelle passen. Die Lernpfadkopien bleiben unverändert; jede spätere Übernahme muss die Quell- und Skripthashes sowie eine unabhängige redaktionelle Prüfung binden. Keine eigenen Produktionsaufträge, keine Veröffentlichung und keine Selbstfreigabe.
'''


def build(selection, repos, gate):
    result = gate()
    if not isinstance(result, dict) or result.get('gateOpen') is not True or result.get('publicCataloguesVerified') is not True:
        raise ValueError('The required 50-path live gate did not pass')
    if len(repos) != 2 or repos[0].resolve() == repos[1].resolve():
        raise ValueError('Two distinct repositories required')
    if not isinstance(selection, dict) or selection.get('language') != 'de':
        raise ValueError('Explicit German selection required')
    groups = selection.get('groups')
    if not isinstance(groups, list) or not 1 <= len(groups) <= 2:
        raise ValueError('One or two explicit groups required')
    registry_bytes = [(r / 'docs/podcast-rollout-de.json').read_bytes() for r in repos]
    prior_bytes = [(r / 'docs/podcast-new50-de-20261113.json').read_bytes() for r in repos]
    if registry_bytes[0] != registry_bytes[1] or prior_bytes[0] != prior_bytes[1]:
        raise ValueError('Registries or approved 50-path manifests differ')
    registry, prior = json.loads(registry_bytes[0]), json.loads(prior_bytes[0])
    if registry.get('language') != 'de' or registry.get('bestOf') != 8 or prior.get('language') != 'de' or prior.get('requested') != 50:
        raise ValueError('Invalid rollout or phase gate manifest')
    rows = registry.get('paths')
    if not isinstance(rows, list) or any(not isinstance(x, dict) or not isinstance(x.get('id'), str) for x in rows):
        raise ValueError('Invalid registry paths')
    by_id = {x['id']: x for x in rows}
    if len(by_id) != len(rows): raise ValueError('Duplicate registry ID')
    prior_rows = prior.get('paths')
    if not isinstance(prior_rows, list) or len(prior_rows) != 50 or any(not isinstance(x, dict) or not isinstance(x.get('id'), str) for x in prior_rows):
        raise ValueError('Invalid previous phase manifest')
    prior_ids = {x['id'] for x in prior_rows}
    if len(prior_ids) != 50: raise ValueError('Duplicate previous phase ID')
    used_ids, used_names, used_sources, output = set(), set(), set(), []
    for group in groups:
        if not isinstance(group, dict): raise ValueError('Invalid group')
        name, ids = group.get('name'), group.get('ids')
        if (not isinstance(name, str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,40}', name) or name in used_names or
                not isinstance(ids, list) or not ids or len(ids) > 1000):
            raise ValueError('Invalid group name or explicit IDs')
        used_names.add(name)
        entries = []
        for ident in ids:
            if not isinstance(ident, str) or ident not in by_id or ident in used_ids or ident in prior_ids:
                raise ValueError('Unknown, repeated or previously selected ID')
            used_ids.add(ident)
            row = by_id[ident]
            if row.get('status') != 'needs-script' or type(row.get('number')) is not int or row['number'] < 0:
                raise ValueError('Only registered, untreated lesson IDs may be selected')
            planned = row.get('plannedScript')
            if not isinstance(planned, str) or not planned.startswith('podcast-scripts/'):
                raise ValueError('Missing registered planned script path')
            for repo in repos:
                folder = (repo / planned).parent.resolve()
                if not folder.is_relative_to((repo / 'podcast-scripts').resolve()):
                    raise ValueError('Unsafe planned script directory')
                if list(folder.glob(f"{row['number']:02d}-*.json")):
                    raise ValueError('Lesson already has an authored script')
            source = row.get('source')
            if source in used_sources: raise ValueError('Multiple IDs point to same source')
            used_sources.add(source)
            values = [core.checked_path(repo, source, 'learning-paths').read_bytes() for repo in repos]
            if values[0] != values[1]: raise ValueError('Lesson sources differ between repositories')
            lesson = json.loads(values[0])
            if lesson.get('podcast') or lesson.get('key') != ident.rsplit('/', 1)[-1] or not isinstance(lesson.get('screens'), list) or not lesson['screens']:
                raise ValueError('Lesson is already published or has invalid identity/screens')
            entries.append({'id': ident, 'source': source, 'sourceSha256': hashlib.sha256(values[0]).hexdigest(), 'bytes': values[0]})
        output.append({'name': name, 'entries': entries})
    return {'registrySha256': hashlib.sha256(registry_bytes[0]).hexdigest(),
            'priorManifestSha256': hashlib.sha256(prior_bytes[0]).hexdigest(), 'groups': output}


def write_new(path, data):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, 'wb') as stream: stream.write(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--selection', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    target = args.output.absolute()
    if (target.exists() or target.is_symlink() or not target.parent.is_dir() or target.parent.stat().st_mode & 0o077 or
            any(target.resolve().is_relative_to(p.resolve()) for p in (*core.REPOS, core.PUBLIC))):
        raise ValueError('Output must be new, private and outside repositories/public audio')
    selection_bytes = args.selection.read_bytes()
    prepared = build(json.loads(selection_bytes), core.REPOS, core.live_gate)
    os.mkdir(target, 0o700)
    for group in prepared['groups']:
        directory = target / group['name']; directory.mkdir(mode=0o700)
        for index, entry in enumerate(group['entries'], 1):
            name = 'lesson-%04d.json' % index
            write_new(directory / name, entry.pop('bytes'))
            entry['copy'] = name
        manifest = {'language': 'de', 'draftOnly': True, 'selectionSha256': hashlib.sha256(selection_bytes).hexdigest(),
                    'registrySha256': prepared['registrySha256'], 'priorManifestSha256': prepared['priorManifestSha256'],
                    'group': group['name'], 'lessons': group['entries']}
        write_new(directory / 'manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2).encode())
        write_new(directory / 'AUFTRAG.txt', INSTRUCTIONS.encode())
    print(json.dumps({'groups': len(prepared['groups']), 'lessons': sum(len(g['entries']) for g in prepared['groups']),
                      'output': str(target), 'draftOnly': True}, ensure_ascii=False))


if __name__ == '__main__': main()
