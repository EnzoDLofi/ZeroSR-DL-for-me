"""Offline checks for the local Android post-motion source and binary audit."""
import csv
import hashlib
import json
from pathlib import Path
import shutil
import struct
import tempfile
import unittest
from unittest.mock import patch

import stage_post as post
from rebuild_post import BASE
from trial_delta import FIELDS, REFERENCES


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Measured(unittest.TestCase):
    def test_bound_public_evidence(self):
        for name in ('aa', 'ab', 'ac'):
            folder = post.HERE / 'evidence' / name
            pin = post.digest(folder / 'index.json')
            self.assertEqual(post.read_index(folder, pin)['override']['revision'], BASE)
            with self.assertRaisesRegex(ValueError, 'wrong comparison'):
                post.read_index(folder, '0' * 64)

    def test_evidence_is_not_just_a_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / 'evidence'
            shutil.copytree(post.HERE / 'evidence/ab', copy)
            delta = copy / 'deltas.csv'
            with delta.open() as f:
                rows = list(csv.DictReader(f))
            names = post.load(copy)[1]
            row = next(r for r in rows if r['condition'] in names and r['reference'] in REFERENCES)
            row[FIELDS[0]] = 'NaN'
            with delta.open('w') as f:
                writer = csv.DictWriter(f, fieldnames=list(row))
                writer.writeheader()
                writer.writerows(rows)
            index = copy / 'index.json'
            record = json.loads(index.read_text())
            record['assets']['deltas.csv'] = post.digest(delta)
            index.write_text(json.dumps(record))
            with self.assertRaisesRegex(ValueError, 'nonfinite public metric'):
                post.read_index(copy, post.digest(index))


class Local(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.tree = root / 'integration'
        self.target = self.tree / post.DD
        self.before = root / 'control'
        self.after = root / 'trial'
        self.before.mkdir()
        self.programs = {}
        for i, ident in enumerate({**post.ENABLED, **post.DISABLED}):
            data = struct.pack('<II', 0x07230203, i + 1)
            self.programs[ident] = data
            (self.before / (ident.replace('.', '_') + '.h')).write_text(post.check.header(ident, data))
        src = 'jsr_acc_half.frag'
        (self.before / src).write_text('original\n')
        (self.before / 'included.glsl').write_text('shared\n')
        shutil.copytree(self.before, self.target / post.COMP)
        shutil.copytree(self.before, self.after)
        name = 'jsr_post_half.frag'
        self.old = self.programs[name]
        header = name.replace('.', '_') + '.h'
        data = self.programs[name] = struct.pack('<II', 0x07230203, 99)
        (self.after / header).write_text(post.check.header(name, data))
        (self.after / src).write_text('updated\n')
        self.record = {
            'fixed': '1' * 64,
            'override': {
                'revision': BASE, 'source': post.digest(self.before / src),
                'shader': sha(data), 'ordinary_spirv': sha(self.programs['jsr_acc_half.frag']),
                'flags': ['JSR_POST'],
                'patch': '4' * 64, 'inputs': {n: post.digest(self.after / n) for n in (src, header)},
            },
        }
        files = {str(post.COMP / p.name): post.digest(p) for p in self.before.iterdir()}
        self.inventory = self.target / 'EXPORT.json'
        self.inventory.write_text(json.dumps({'files': files}))
        self.pin = '5' * 64
        self.lib = root / 'arm64.so'
        self.elf = b'\x7fELF\x02\x01' + bytes(12) + b'\xb7\x00'
        self.content = self.elf + b''.join(self.programs.values())
        self.lib.write_bytes(self.content)
        post.git(self.tree, 'init', '--quiet')
        self.revision = self.commit()

    def commit(self):
        post.git(self.tree, 'add', '.')
        post.git(self.tree, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                 '-c', 'commit.gpgSign=false', '-c', 'core.hooksPath=/dev/null', 'commit', '-qm', 'fixture')
        return post.git(self.tree, 'rev-parse', 'HEAD')

    def materialize(self):
        return post.materialize(self.target, self.revision, self.pin, self.before, self.after, self.record)

    def verify(self):
        with patch.object(post, 'read_index', return_value=self.record):
            result = post.verify(self.tree, None, self.pin, self.lib)
        self.assertEqual(result['programs'], {n: sha(p) for n, p in self.programs.items()})
        self.assertEqual(result['library'], sha(self.content))

    def test_original_and_committed_variant(self):
        self.materialize()
        self.verify()
        self.commit()
        self.verify()
        with self.assertRaisesRegex(ValueError, 'trial already staged'):
            self.materialize()
        (self.tree / 'extra').touch()
        with self.assertRaisesRegex(ValueError, 'tree changes'):
            self.verify()
        self.commit()
        with self.assertRaisesRegex(ValueError, 'integration revision'):
            self.verify()

    def test_header_and_export_drift(self):
        before = self.inventory.read_bytes()
        (self.after / 'jsr_post_frag.h').write_text('changed ordinary dependency')
        with self.assertRaisesRegex(ValueError, 'unexpected module change'):
            self.materialize()
        self.assertEqual(before, self.inventory.read_bytes())
        p = self.target / post.COMP / 'included.glsl'
        p.unlink()
        p.symlink_to(self.before / p.name)
        with self.assertRaisesRegex(ValueError, 'unexpected export path'):
            self.materialize()

    def test_cannot_relabel_old_or_new_files(self):
        self.materialize()
        info = json.loads(self.inventory.read_text())
        info[post.TRIAL]['old']['unexpected'] = '1' * 64
        self.inventory.write_text(json.dumps(info))
        with self.assertRaisesRegex(ValueError, 'source variant'):
            self.verify()
        (self.target / post.COMP / 'jsr_post_half_frag.h').write_text('stale')
        with self.assertRaisesRegex(ValueError, 'changed export'):
            self.verify()

    def test_exactly_one_arm64_copy(self):
        self.materialize()
        for content, error in ((self.content[4:], 'arm64'), (self.elf, 'missing'),
                               (self.content + self.old, 'stale'), (self.content * 2, 'duplicate')):
            self.lib.write_bytes(content)
            with self.assertRaisesRegex(ValueError, error):
                self.verify()


if __name__ == '__main__':
    unittest.main()
