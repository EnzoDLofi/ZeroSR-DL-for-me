"""Public preflight and private delivery checks on synthetic packets only."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / 'longshot'))
import delivery as d
import holdout as h
import review_holdout as review


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name).resolve()
        self.a = a = SimpleNamespace(archive=root / 'archive', packet=root / 'packet',
                                     public=root / 'public', plan=root / 'plan.json',
                                     review=root / 'review', results=root / 'results',
                                     verification='v' * 64)
        for path in (a.archive, a.packet, a.public, a.review, a.results):
            path.mkdir(mode=0o700)
        self.addCleanup(patch.stopall)
        patch.object(h, 'local').start()
        patch.object(d, 'local').start()
        patch.object(h, 'audit', side_effect=AssertionError('opened private takes')).start()
        patch.dict(h.PINS, {'pilot': (7, h.write(a.archive / 'pilot-witness.json', {}))}).start()
        worker = a.packet / 'primary'
        worker.write_bytes(b'\x7fELFinert')
        worker.chmod(0o500)
        self.sha = h.digest(worker)
        self.arm = {'verdict': [0]*24, 'locked_total': list(range(1, 25)), 'voted': 0,
                    'rgba_sha256': 'a'*64, 'temporal': True, 'grid': 'any', 'sharp': 0,
                    'recenter_option': False, 'provider': 'synthetic'}
        self.trial = {'binary_sha256': self.sha, 'candidate': self.arm}
        a.candidate = [('primary', worker, a.public, 'a'*64)]
        a.commitment = h.write(a.packet / 'freeze.json',
                               dict(frozen_utc=h.now(), **h.identity(a.packet, ['primary'], d.pins())))

    def logs(self, path, count=14):
        path.mkdir(parents=True)
        (path / 'stdout.txt').write_text(''.join(f'{t} {t%4} 0 {t+1} 150\n' for t in range(24)))
        (path / 'stderr.txt').write_text(
            '' if count is None else f'post_motion=1\npost_motion_sources={count}\n')

    def nominate(self):
        a = self.a
        pilot = {'locked': 24, 'enhanced': 14, 'split': 's'*64}
        self.logs(a.public / 'pilot/trial/zero')
        h.write(a.public / 'pilot/trial/report.json', self.trial)
        h.write(a.public / 'checks.json', {'post_motion': True, 'pilot': pilot,
                                          'candidate': {'workers': {'zero': self.sha}}})
        with patch.object(d, 'verify') as verify, patch.object(d, 'pilot_gate', return_value=pilot), \
             patch.object(h, 'verify_trial', return_value=pilot['split']) as check:
            data = d.nominate(a)
            verify.assert_called_once_with(a.public, a.candidate[0][3])
            self.assertEqual(check.call_args.args[:3], (a.archive, a.public / 'pilot', 'pilot'))
        a.receipt = h.write(a.plan, data)
        return d.packet(a)[0]

    def test_public_only_and_frozen_identity(self):
        self.assertEqual(self.nominate()['order'], ['primary'])
        data = d.read(self.a.plan)
        self.assertEqual(data['candidates']['primary']['pilot']['enhanced'], 14)
        data['candidates']['primary']['worker'] = '0'*64
        self.a.plan.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'different nomination'):
            d.packet(self.a)
        self.a.receipt = h.digest(self.a.plan)
        with self.assertRaisesRegex(ValueError, 'packet differs'):
            d.packet(self.a)

    def test_acknowledgment_and_history(self):
        a = self.a
        self.logs(a.public / 'off', None)
        self.assertIsNone(d.delivery(a.public / 'off', self.arm, False)['enhanced'])
        with self.assertRaisesRegex(ValueError, 'unconfirmed'):
            d.delivery(a.public / 'off', self.arm, True)
        self.logs(a.public / 'none', 0)
        self.assertEqual(d.delivery(a.public / 'none', self.arm, True)['enhanced'], 0)
        self.arm['verdict'][7] = 1
        with self.assertRaisesRegex(ValueError, 'history'):
            d.delivery(a.public / 'none', self.arm, True)

    def test_both_replays_and_separate_key(self):
        a = self.a
        frozen = self.nominate()
        folder = a.review / 'private'
        receipt = {'commitment': a.commitment, 'verification': a.verification, 'seed': 10101,
                   'sets': {'set-01': 'assignment'}, 'replays': {}}
        for label in h.TESTS:
            trial = a.results / label / 'primary'
            repeat = folder / label / 'primary'
            self.logs(trial / 'zero')
            h.write(trial / 'report.json', self.trial)
            self.logs(repeat)
            (repeat / 'out.rgba').touch()
            with patch.object(review, 'run_zero', return_value=self.arm):
                entry = review.rerender(a, 'primary', label, None, repeat)
            receipt['replays'][label] = {'primary': entry[3]}
        a.motion = h.write(folder / 'receipt.json', receipt)
        log = repeat / 'stderr.txt'
        with patch.object(d, 'sealed', return_value=frozen):
            result = d.report(a)
            self.assertEqual(tuple(result['takes']), h.TESTS)
            self.assertNotIn('assignment', json.dumps(result))
            self.assertNotIn('seed', result)
            self.assertNotIn('set-01', json.dumps(result))
            before = log.read_text()
            log.write_text(before + 'extra\n')
            with self.assertRaisesRegex(ValueError, 'logs changed'):
                d.report(a)
            log.write_text(before.replace('14', '12'))
            with self.assertRaisesRegex(ValueError, 'repeated delivery'):
                d.report(a)
            log.write_text(before)
            receipt['verification'] = 'v'*63
            (folder / 'receipt.json').write_text(json.dumps(receipt))
            a.motion = h.digest(folder / 'receipt.json')
            with self.assertRaisesRegex(ValueError, 'different comparison'):
                d.report(a)
