"""Recreate the measured RGSS input frames on one CPU and keep their true object indices."""
import argparse
import json
import os
import resource
import sys
import tempfile
from pathlib import Path

from instrument import HERE, digest, require
from isolated import local, plain
from split import one_cpu

sys.path.insert(0, str(HERE.parent))
from cycles_capture import CASES, fresh_render, read_case


def run(a):
    one_cpu()
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    for p in (a.cache, a.output.parent):
        local(p)
        require(p.resolve() == p, 'use direct local paths')
    require(a.output.parent.stat().st_uid == os.getuid() and not a.output.parent.stat().st_mode & 0o077
            and not a.output.is_relative_to(a.cache), 'separate private output required')
    case = CASES[a.cache.name]
    clip = case.clip('rgss')
    captured = json.loads((HERE.parent / 'evidence/turbine/provenance.json').read_text())['captures'][a.cache.name]
    baseline = captured['engine']
    blender = Path('/usr/bin/blender')
    setup = argparse.Namespace(**case.settings(), cycles=a.cache)
    require(digest(blender) == baseline['blender_sha256'] and read_case(setup) == baseline, 'different renderer')
    a.output.mkdir()
    program = HERE / 'instance_pass.py'
    with tempfile.TemporaryDirectory(dir=a.output) as temporary:
        source = Path(temporary)
        witness = fresh_render(blender, source, case, 'rgss', False, a.output / 'render.log', program=program)
        observed = clip.inspect(source)
        for key, prior in baseline['sources']['rgss'].items():
            require(prior == observed[key], f'different rendered input {key}')
        # The original maxima include both low- and high-resolution passes.
        # Check render identity exactly and require every input-only maximum
        # to remain bounded by the earlier union.
        recorded = baseline['proofs']['rgss']
        require(witness.keys() == recorded.keys(), 'different rendering measurements')
        for key, prior in recorded.items():
            fixed = key in ('version', 'engine', 'build', 'device', 'mesh_objects', 'frames')
            require(witness[key] == prior if fixed else 0 <= witness[key] <= prior,
                    f'inconsistent rendering witness {key}')
        ids = plain(source / 'input_index.u32')
        require(ids.stat().st_size == clip.iw*clip.ih*clip.frames*4, 'short index stream')
        receipt = {'scene': a.cache.name, 'input_index_sha256': digest(ids), 'engine_sha256': baseline['index_sha256'],
                   'pass_sha256': digest(program), 'sources': baseline['sources']['rgss'], 'proof': witness}
        ids.rename(a.output / ids.name)
    with (a.output / 'instances.json').open('x') as stream:
        json.dump(receipt, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write('\n')
    print('PASS true low-resolution instance pass', receipt['input_index_sha256'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cache', type=Path)
    parser.add_argument('output', type=Path)
    run(parser.parse_args())
