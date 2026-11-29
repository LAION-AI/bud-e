import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('author_work', Path(__file__).resolve().parents[1] / 'scripts/prepare-podcast-author-work.py')
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class AuthorWorkTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); root = Path(self.tmp.name)
        self.repos = [root / 'one', root / 'two']
        self.rows = [{'id': 'a/b/first', 'source': 'learning-paths/a/b/01.json', 'plannedScript': 'podcast-scripts/a/01-first.json', 'status': 'needs-script', 'number': 1},
                     {'id': 'a/b/second', 'source': 'learning-paths/a/b/02.json', 'plannedScript': 'podcast-scripts/a/02-second.json', 'status': 'needs-script', 'number': 2}]
        prior = {'language': 'de', 'requested': 50, 'paths': [{'id': 'old/%s' % i} for i in range(50)]}
        for repo in self.repos:
            for name, data in [('docs/podcast-rollout-de.json', {'language': 'de', 'bestOf': 8, 'paths': self.rows}),
                               ('docs/podcast-new50-de-20261113.json', prior),
                               ('learning-paths/a/b/01.json', {'key': 'first', 'screens': [{'key': 'screen'}]}),
                               ('learning-paths/a/b/02.json', {'key': 'second', 'screens': [{'key': 'screen'}]})]:
                p = repo / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(json.dumps(data))
        self.selection = {'language': 'de', 'groups': [{'name': 'gruppe-a', 'ids': ['a/b/first']}, {'name': 'gruppe-b', 'ids': ['a/b/second']}]}
        self.gate = lambda: {'gateOpen': True, 'publicCataloguesVerified': True}

    def tearDown(self): self.tmp.cleanup()

    def test_two_groups_and_exact_bytes(self):
        result = mod.build(self.selection, self.repos, self.gate)
        entry = result['groups'][0]['entries'][0]
        self.assertEqual(entry['bytes'], (self.repos[0] / self.rows[0]['source']).read_bytes())
        self.assertEqual(entry['sourceSha256'], mod.core.sha(entry['bytes']))
        self.assertIn('Keine eigenen Produktionsaufträge', mod.INSTRUCTIONS)

    def test_closed_gate_and_duplicate_or_excess_groups(self):
        with self.assertRaises(ValueError): mod.build(self.selection, self.repos, lambda: {'gateOpen': False})
        self.selection['groups'][1]['ids'] = ['a/b/first']
        with self.assertRaises(ValueError): mod.build(self.selection, self.repos, self.gate)
        self.selection['groups'].append({'name': 'c', 'ids': ['a/b/second']})
        with self.assertRaises(ValueError): mod.build(self.selection, self.repos, self.gate)

    def test_mismatched_repositories_and_existing_podcast_or_script(self):
        source = self.repos[1] / self.rows[0]['source']; source.write_text('{}')
        with self.assertRaises(ValueError): mod.build(self.selection, self.repos, self.gate)
        source.write_bytes((self.repos[0] / self.rows[0]['source']).read_bytes())
        for repo in self.repos:
            source = repo / self.rows[0]['source']; data = json.loads(source.read_text()); data['podcast'] = {'src': 'old'}; source.write_text(json.dumps(data))
        with self.assertRaises(ValueError): mod.build(self.selection, self.repos, self.gate)
        for repo in self.repos:
            source = repo / self.rows[0]['source']; data = json.loads(source.read_text()); del data['podcast']; source.write_text(json.dumps(data))
        script = self.repos[0] / self.rows[0]['plannedScript']; script.parent.mkdir(parents=True); script.write_text('{}')
        with self.assertRaises(ValueError): mod.build(self.selection, self.repos, self.gate)


if __name__ == '__main__': unittest.main()
