"""Exercise the private holdout gate only with synthetic evidence and inert executables."""
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / 'longshot'))
import holdout as h
import review_holdout as view


class GateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.addCleanup(patch.stopall)
        patch.object(h, 'local').start()
        pins = {}
        for i, name in enumerate(h.PINS):
            for folder in ('take' + str(i), name, 'replay-' + name):
                (self.work / folder).mkdir(mode=0o700)
            pins[name] = (i, h.write(self.work / f'{name}-witness.json', {'label': name}))
        patch.object(h, 'PINS', pins).start()
        patch.object(h, 'receipts', lambda _, source, __: {'label': source.name}).start()
        self.packet = self.work / 'commit'
        self.program = self.work / 'trial'
        self.program.write_bytes(b'\x7fELFfixture only')
        self.program.chmod(0o700)
        self.names = [('alpha', self.program)]
        self.final = self.work / 'results'

    def test_empty_duplicate_and_reserved(self):
        for names in ([], ['split'], ['minimum'], ['zero'], ['aa', 'aa'], ['../program'], ['42'], ['UP']):
            with self.assertRaisesRegex(ValueError, 'aliases'):
                h.names_valid(names)

    def test_archive(self):
        self.assertEqual(set(h.audit(self.work)), set(h.PINS))
        with patch.object(h, 'receipts', lambda *a: {}), self.assertRaisesRegex(ValueError, 'evidence'):
            h.audit(self.work)
        (self.work / 'warm2-witness.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'witness'):
            h.audit(self.work)

    def test_freeze(self):
        commit = h.freeze(self.work, self.packet, self.names)
        witnesses = h.audit(self.work)
        self.assertEqual(h.check(self.packet, commit, witnesses)['binaries']['alpha'], h.digest(self.program))
        self.program.write_bytes(b'new build')
        h.check(self.packet, commit, witnesses)
        with self.assertRaisesRegex(ValueError, 'commitment'):
            h.check(self.packet, 'a'*64, witnesses)
        frozen = self.packet / 'alpha'
        frozen.chmod(0o700)
        frozen.write_bytes(b'\x7fELFnew')
        frozen.chmod(0o500)
        with self.assertRaisesRegex(ValueError, 'after freeze'):
            h.check(self.packet, commit, witnesses)

    def test_review_requires_verified_completion(self):
        args = SimpleNamespace(archive=self.work, packet=self.packet, results=self.final,
                               commitment='f'*64, verification='a'*64)
        self.final.mkdir(mode=0o700)
        with patch.object(h, 'audit', side_effect=AssertionError('read before receipt')):
            with self.assertRaises(ValueError):
                view.sealed(args)
            h.write(self.final / 'verified.json', {'commitment': args.commitment})
            with self.assertRaisesRegex(ValueError, 'receipt'):
                view.sealed(args)

    def test_order_and_late_failure(self):
        commit = h.freeze(self.work, self.packet, self.names)
        order = []

        def trial(job):
            self.assertTrue((self.final / 'opened.json').is_file())
            self.assertFalse((self.final / 'verified.json').exists())
            self.assertEqual(job.binary, [('alpha', self.packet / 'alpha')])
            self.assertTrue(job.all and job.minimum and not job.retain)
            order.append(job.source.name)
            print('results are private until all trials pass')
            if job.source.name == 'warm2':
                raise RuntimeError('second trial failure')

        stream = StringIO()
        with patch.object(h, 'verify_trial', return_value='digest'), patch.object(h, 'split_run', trial), \
             redirect_stdout(stream), self.assertRaisesRegex(RuntimeError, 'failure'):
            h.evaluate(self.work, self.packet, commit, self.final)
        self.assertEqual(order, list(h.TESTS))
        self.assertFalse((self.final / 'verified.json').exists())
        self.assertEqual(stream.getvalue(), '')

    def test_success_and_trace_corruption(self):
        commit = h.freeze(self.work, self.packet, self.names)
        plan = h.check(self.packet, commit, h.audit(self.work))

        def trial(job):
            job.output.mkdir()
            (job.output / 'minimum').mkdir()

            def record(folder):
                (folder / 'split.txt').write_text('observations')
                (folder / 'split').write_text('binary')
                names = ['zero', 'alpha', *(n for n in h.BASE if n != 'zero')]
                inputs = {name: {} for name in names}
                inputs['alpha'] = {'binary_sha256': h.digest(self.packet / 'alpha')}
                return {'receipt_sha256': h.digest(job.receipt), 'truth': None, 'inputs': inputs,
                        'trace_sha256': h.digest(folder / 'split.txt'), 'binary_sha256': h.digest(folder / 'split'),
                        'targets': {}, 'arms': {name: {'raw': 1} for name in names}}

            h.write(job.output / 'split.json', {**record(job.output), 'minimum': record(job.output / 'minimum')})

        with patch.object(h, 'scores'), patch.object(h, 'split_run', trial), patch.object(h, 'print_results') as report, \
                redirect_stdout(StringIO()):
            h.evaluate(self.work, self.packet, commit, self.final)
        self.assertTrue((self.final / 'verified.json').is_file())
        self.assertEqual(report.call_count, 4)
        args = SimpleNamespace(archive=self.work, packet=self.packet, results=self.final,
                               commitment=commit, verification=h.digest(self.final / 'verified.json'))
        with patch.object(h, 'scores'):
            self.assertEqual(view.sealed(args), plan)
            before = (self.final / 'opened.json').read_text()
            (self.final / 'opened.json').write_text(before + '\n')
            with self.assertRaisesRegex(ValueError, 'partial'):
                view.sealed(args)
            (self.final / 'opened.json').write_text(before)
        folder = self.final / 'warm2'
        (folder / 'minimum/split.txt').write_text('different')
        with self.assertRaisesRegex(ValueError, 'changed analysis'):
            h.verify_trial(self.work, folder, 'warm2', plan)
        with patch.object(h, 'scores'), self.assertRaisesRegex(ValueError, 'changed analysis'):
            view.sealed(args)

    def test_blind_view_keeps_keys_out_of_set_folders(self):
        args = SimpleNamespace(archive=self.work, packet=self.packet, results=self.final, bin=None,
                               commitment='f'*64, verification='d'*64, output=self.work / 'review')
        fake = {'order': ['alpha', 'eta']}
        controls = ['zero', 'dlss', 'fsr4']

        def render(a, name, label, clip, folder):
            folder.mkdir()
            pic = folder / 'out.rgba'
            pic.touch()
            return name, pic, 'hash', {}

        def build(dest, seed, setup, tracks, key):
            self.assertEqual(tracks[:3], controls)
            self.assertEqual(len(tracks), 4)
            self.assertEqual(key.parent, args.output / 'private')
            dest.mkdir()
            (dest / 'index.html').write_text('neutral')
            key.write_text('private')

        with patch.object(h, 'owner'), patch.object(view, 'sealed', return_value=fake), \
                patch.object(view, 'identities', return_value=(None, controls)), \
                patch.object(view, 'source_info', return_value=(None, None)), \
                patch.object(view, 'rerender', render), patch.object(view, 'build_tracks', build), \
                redirect_stdout(StringIO()):
            with self.assertRaisesRegex(ValueError, 'outside'):
                view.prepare(args)
            args.archive = self.work / 'archive'
            view.prepare(args)
        receipt = json.loads((args.output / 'private/receipt.json').read_text())
        self.assertEqual({(v['label'], v['candidate']) for v in receipt['sets'].values()},
                         {(t, n) for t in h.TESTS for n in fake['order']})
        pages = args.output / 'view'
        self.assertEqual(len(list(pages.rglob('index.html'))), 5)
        self.assertFalse(list(pages.rglob('*.json')))
        self.assertNotIn('alpha', (pages / 'index.html').read_text())


if __name__ == '__main__':
    unittest.main()
