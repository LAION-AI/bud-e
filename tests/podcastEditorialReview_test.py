import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('editorial_review', Path(__file__).resolve().parents[1] / 'scripts/validate-podcast-editorial-review.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class EditorialReviewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repos = [Path(self.tmp.name) / n for n in ('one', 'two')]
        source, script = 'learning-paths/a/b/01.json', 'podcast-scripts/a/01.json'
        registry = {'language': 'de', 'bestOf': 8, 'paths': [{'id': 'a/b/key', 'source': source, 'plannedScript': script}]}
        for repo in self.repos:
            for path, value in ((source, {'key': 'key'}), (script, {'title': 'title'}), ('docs/podcast-rollout-de.json', registry)):
                dest = repo / path; dest.parent.mkdir(parents=True, exist_ok=True); dest.write_text(json.dumps(value))
        choice = {'id': 'a/b/key', 'sourceSha256': module.prepare.sha((self.repos[0] / source).read_bytes()),
                  'scriptSha256': module.prepare.sha((self.repos[0] / script).read_bytes())}
        self.selection = {'language': 'de', 'bestOf': 8, 'requested': 1, 'paths': [choice]}
        self.artifact = {**choice, 'version': 1, 'source': source, 'script': script, 'authorId': 'author',
                         'reviewerId': 'reviewer', 'independentReview': True, 'approved': True,
                         'checks': {name: True for name in module.CHECKS}}

    def tearDown(self): self.tmp.cleanup()

    def test_valid_declaration(self):
        self.assertEqual(module.verify(self.selection, self.artifact, self.repos)['id'], 'a/b/key')

    def test_each_confirmation_is_required(self):
        for key in module.CHECKS:
            with self.subTest(key=key):
                self.artifact['checks'][key] = False
                with self.assertRaises(ValueError): module.verify(self.selection, self.artifact, self.repos)
                self.artifact['checks'][key] = True

    def test_independent_id_and_selected_id_required(self):
        self.artifact['reviewerId'] = ' Author '
        with self.assertRaises(ValueError): module.verify(self.selection, self.artifact, self.repos)
        self.artifact['reviewerId'] = 'reviewer'; self.artifact['id'] = 'a/b/other'
        with self.assertRaises(ValueError): module.verify(self.selection, self.artifact, self.repos)

    def test_hash_and_both_repositories_are_bound(self):
        self.artifact['scriptSha256'] = '0' * 64
        with self.assertRaises(ValueError): module.verify(self.selection, self.artifact, self.repos)
        self.artifact['scriptSha256'] = self.selection['paths'][0]['scriptSha256']
        (self.repos[1] / self.artifact['source']).write_text('{}')
        with self.assertRaises(ValueError): module.verify(self.selection, self.artifact, self.repos)

    def test_unapproved_or_wrong_path_fails(self):
        self.artifact['approved'] = False
        with self.assertRaises(ValueError): module.verify(self.selection, self.artifact, self.repos)
        self.artifact['approved'] = True; self.artifact['source'] = 'learning-paths/other.json'
        with self.assertRaises(ValueError): module.verify(self.selection, self.artifact, self.repos)


if __name__ == '__main__': unittest.main()
