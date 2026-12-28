"""Retained stream, provenance and byte-error audit tests."""
import json
from pathlib import Path
import tempfile
import unittest

from clips import Clip
from redraw import audit
from repeat import compare


class RepeatTests(unittest.TestCase):
    def test_streams(self):
        with tempfile.TemporaryDirectory() as temp:
            a, b = Path(temp) / 'a', Path(temp) / 'b'
            a.write_bytes(b'\xff\x01\x02\xff' * (2*4096))
            b.write_bytes((b'\x00\x01\x02\xff' + b'\xff\x01\x02\x00') * 4096)
            clip = Clip(64, 64, 64, 64, 2, 30, 'rgss')
            self.assertEqual(compare(a, b, clip), [8192, 4096, 4096, 42.5, 255, 4096])
            b.write_bytes(b'')
            with self.assertRaisesRegex(ValueError, 'wrong repeat size'):
                compare(a, b, clip)

    def test_redraw(self):
        report = dict(schema=1, settings={}, build={}, textures={}, driver={}, sources={}, complete=True,
                      reference={'truth': 'old'}, results={'a': dict(segments=[{'gpu_us': [7],
                      'provider': 'genuine'}], sha256='old', settled=dict(mae=0, psnr=30, flicker=3,
                      severe_ppm=4, linear_rmse=.04))})
        with tempfile.TemporaryDirectory() as temp:
            a, b = Path(temp) / 'a', Path(temp) / 'b'
            a.write_text(json.dumps(report))
            report['reference']['truth'] = 'new'
            arm = report['results']['a']
            arm['segments'][0]['gpu_us'][0] = 9
            b.write_text(json.dumps(report))
            self.assertEqual(audit(a, b)['identical_outputs'], ['a'])
            arm['sha256'] = 'new'
            b.write_text(json.dumps(report))
            self.assertEqual(audit(a, b)['changed_outputs']['a'][1]['sha256'], 'new')
            arm['segments'][0]['provider'] = 'different'
            b.write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, 'changed provider context'):
                audit(a, b)
            report['sources']['motion'] = 'unexpected'
            b.write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, 'changed sources'):
                audit(a, b)


if __name__ == '__main__':
    unittest.main()
