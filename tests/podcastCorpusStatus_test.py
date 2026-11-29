import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('corpus_status_test', SCRIPTS / 'aggregate-podcast-corpus-status.py')
status = importlib.util.module_from_spec(spec); spec.loader.exec_module(status)


def catalogue(metadata=None):
    return {'subjects': [{'key': 'subject', 'modules': [{'key': 'module', 'paths': [
        {'key': 'path', 'podcast': metadata}, {'key': 'other'}]}]}], 'errors': [], 'warnings': [], 'scannedAt': 1}


class CorpusStatusTest(unittest.TestCase):
    def test_catalogue_counts_only_active_german_metadata(self):
        self.assertEqual(status.catalogue(catalogue())['activeGermanPodcastMetadata'], 0)
        self.assertEqual(status.catalogue(catalogue({'language': 'en'}))['activeGermanPodcastMetadata'], 0)
        self.assertEqual(status.catalogue(catalogue({'language': 'de', 'src': '/learning-audio/a.mp3'}))['activeGermanPodcastMetadata'], 1)

    def test_actual_both_site_catalogues_and_no_implied_asset_verification(self):
        result = status.observe_sites(lambda url: catalogue({'language': 'de', 'src': '/learning-audio/a.mp3'}))
        self.assertTrue(result['bothCataloguesVerified']); self.assertTrue(result['germanPodcastMetadataMatches'])
        self.assertEqual(result['activeOnBothSites'], 1); self.assertFalse(result['publicAssetBytesReverified'])
        self.assertNotIn('podcasts', result['sites'][status.SITES[0]])

    def test_failed_site_never_invents_live_progress(self):
        def fetch(url):
            if 'school.' in url: raise OSError('offline')
            return catalogue({'language': 'de'})
        result = status.observe_sites(fetch)
        self.assertFalse(result['bothCataloguesVerified']); self.assertIsNone(result['activeOnBothSites'])

    def test_generated_and_materialized_are_separate_from_published(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            tasks = [{'id': 'a', 'kind': 'lesson'}, {'id': 'b', 'kind': 'retake', 'reviewKind': 'lesson-turn-retake'},
                     {'id': 'c', 'kind': 'retake'}]
            (root / 'order.json').write_text(json.dumps({'tasks': tasks}))
            (root / 'status.json').write_text(json.dumps({'tasks': [{'id': 'a', 'state': 'completed'}, {'id': 'b', 'state': 'running'},
                                                         {'id': 'c', 'state': 'waiting'}], 'updatedAt': 2}))
            result = status.producer(root)
            self.assertEqual(result['groups']['newOriginalLessons']['producerStates'], {'completed': 1})
            self.assertEqual(result['groups']['newOriginalLessons']['materializedArtifactsPresent'], 0)
            self.assertNotIn('published', result)

    def test_assembly_and_activation_errors_are_not_silently_skipped(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name); folder = root / 'montage-plans' / 'lesson'; folder.mkdir(parents=True)
            (folder / 'plan.json').write_text(json.dumps({'taskId': 'lesson', 'lessonId': 'a/b/c', 'candidateCoverage': 1,
                                                        'requiredSpeechTurns': 2, 'unresolvedSourceTurns': [1]}))
            (folder / 'assembly-progress.json').write_text(json.dumps({'phase': 'error-backoff', 'activationError': 'visible failure'}))
            result = status.production_plans(root)
            self.assertEqual(result['counts'], {'error-backoff': 1}); self.assertEqual(result['errors'][0]['error'], 'visible failure')


if __name__ == '__main__': unittest.main()
