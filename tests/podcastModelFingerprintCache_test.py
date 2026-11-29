import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

scripts = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(scripts))
spec = importlib.util.spec_from_file_location('model_fingerprints', scripts / 'diagnose-new-lesson-live-asr.py')
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


class ModelDigestTests(unittest.TestCase):
    def test_unchanged_models_reuse_hash_but_evidence_does_not(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); models = root / 'models'; models.mkdir()
            model = models / 'weights.bin'; model.write_bytes(b'model')
            evidence = root / 'proof.json'; evidence.write_bytes(b'evidence')
            with patch.object(tool.stage, 'digest', wraps=tool.stage.digest) as digest, \
                    patch.object(tool.time, 'time_ns', return_value=model.stat().st_ctime_ns + 2_000_000_000):
                first = tool.fingerprint([evidence], [models])
                self.assertEqual(first, tool.fingerprint([evidence], [models]))
            self.assertEqual(sum(c.args[0] == model for c in digest.call_args_list), 1)
            self.assertEqual(sum(c.args[0] == evidence for c in digest.call_args_list), 2)

    def test_write_with_restored_mtime_invalidates_cache(self):
        with tempfile.TemporaryDirectory() as temp:
            model = Path(temp) / 'weights.bin'; model.write_bytes(b'first')
            first = tool.model_digest(model); stat = model.stat()
            model.write_bytes(b'other'); os.utime(model, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            self.assertNotEqual(first, tool.model_digest(model))

    def test_replacement_inode_invalidates_cache(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); model = root / 'weights.bin'; model.write_bytes(b'first')
            first = tool.model_digest(model); other = root / 'other'; other.write_bytes(b'other'); other.replace(model)
            self.assertNotEqual(first, tool.model_digest(model))


if __name__ == '__main__': unittest.main()
