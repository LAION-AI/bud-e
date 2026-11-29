from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import podcast_decode_cache as tool


class DecodeCacheTests(unittest.TestCase):
    def test_same_actual_bytes_decode_once_and_restoration_is_exception_safe(self):
        with tempfile.TemporaryDirectory() as temp:
            a=Path(temp)/'a';b=Path(temp)/'b';a.write_bytes(b'audio');b.write_bytes(b'audio');calls=[]
            def decoder(path): calls.append(path); return np.array([1.,2.],dtype='float32')
            first=SimpleNamespace(samples=decoder);second=SimpleNamespace(samples=decoder)
            with self.assertRaises(RuntimeError):
                with tool.source_decoders([first,second]):
                    one=first.samples(a);two=second.samples(b)
                    self.assertIs(one,two);self.assertFalse(one.flags.writeable)
                    a.write_bytes(b'changed');first.samples(a)
                    raise RuntimeError('stop')
            self.assertEqual(len(calls),2)
            self.assertIs(first.samples,decoder);self.assertIs(second.samples,decoder)

    def test_mutation_during_decode_is_not_cached(self):
        with tempfile.TemporaryDirectory() as temp:
            a=Path(temp)/'a';a.write_bytes(b'first')
            def decoder(path): path.write_bytes(b'changed'); return np.array([1.],dtype='float32')
            module=SimpleNamespace(samples=decoder)
            with tool.source_decoders([module]),self.assertRaises(ValueError):module.samples(a)

    def test_memory_budget_is_bounded(self):
        with tempfile.TemporaryDirectory() as temp:
            a=Path(temp)/'a';b=Path(temp)/'b';a.write_bytes(b'a');b.write_bytes(b'b');calls=[]
            def decoder(path): calls.append(path); return np.zeros(8,dtype='float32')
            module=SimpleNamespace(samples=decoder)
            with tool.source_decoders([module],maximum_bytes=32):
                module.samples(a);module.samples(b);module.samples(a)
            self.assertEqual(len(calls),3)


if __name__ == '__main__':unittest.main()
