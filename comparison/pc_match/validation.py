#!/usr/bin/env python3
"""Exercise transfer and shader synchronization in the real replay adapters."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import re
import tempfile

from build import digest
from clips import Clip, library_info, load_build, require, run_process
from probe import generate

# Fresh processes for each geometry, including the chart and private pilot
# dimensions. Only a generated four-frame chart reaches these processes.
SIZES = ((1280, 720, 1920, 1080), (960, 540, 1920, 1080), (1600, 900, 1920, 1080),
         (1201, 675, 1920, 1080), (1920, 1080, 1920, 1080),
         (640, 360, 1280, 720), (768, 432, 1152, 648))


def classify(stdout, stderr, count):
    # VK_INSTANCE_LAYERS alone is insufficient. Require the device layer
    # stack in the loader log, then retain *all* validation diagnostics.
    stack = stderr.partition('vkCreateDevice layer callstack')[2]
    require('VK_LAYER_KHRONOS_validation' in stack and
            'libVkLayer_khronos_validation.so' in stack, 'validation layer absent')
    data = stdout + '\n' + stderr
    require(list(map(int, re.findall(r'^frame (\d+) ', stdout, re.M))) == list(range(count)),
            'incomplete dispatches')
    alerts = [line for line in data.splitlines() if
              re.search(r'Validation Error:|SYNC-HAZARD-|VUID-', line)]
    clears = [line for line in data.splitlines() if
              'vkCmdClearColorImage(): WRITE_AFTER_WRITE hazard detected.' in line]
    return {'clean': not alerts, 'alerts': len(alerts),
            'clear_after_unlabelled_barrier': sum('by vkCmdPipelineBarrier.' in x for x in clears),
            'clear_after_ngx_barrier': sum(
                'by vkCmdPipelineBarrier[nv.ngx.dlss.Evaluate]' in x for x in clears)}


def main(args):
    os.environ.update(VK_INSTANCE_LAYERS='VK_LAYER_KHRONOS_validation',
                      VK_LAYER_VALIDATE_SYNC='1', VK_LOADER_DEBUG='layer')
    bins = {'current': args.bin.resolve()}
    if args.before:
        bins['before'] = args.before.resolve()
    libs = {k: getattr(args, k).resolve() for k in ('dlss', 'fsr4') if getattr(args, k)}
    require(libs, 'provide one or both local libraries')
    builds = {name: load_build(root)['bin_sha256'] for name, root in bins.items()}
    libraries = {k: library_info(k, lib)['binary_sha256'] for k, lib in libs.items()}
    rows = []
    args.output.mkdir(mode=0o700)
    for size in SIZES:
        clip = Clip(*size, 4, 30., 'rgss')
        with tempfile.TemporaryDirectory() as temp:
            src = Path(temp) / 'inputs'
            files = generate(src, clip)
            for provider, library in libs.items():
                for name, folder in bins.items():
                    worker = folder / provider
                    require(digest(worker) == builds[name][provider], 'changed adapter')
                    dest = args.output / f'{clip.iw}-{provider}-{name}'
                    image = dest / 'out.rgba'
                    run_process(dest, [worker, src, 'out.rgba', library])
                    require(image.stat().st_size == 4*clip.frames*clip.ow*clip.oh, 'bad output')
                    image.unlink()  # No quality evidence on a validation run.
                    out, err = dest / 'stdout.txt', dest / 'stderr.txt'
                    row = classify(out.read_text(), err.read_text(), clip.frames)
                    rows.append(dict(row, provider=provider, build=name, size=size,
                                     binary=digest(worker), stdout=digest(out), stderr=digest(err)))
                    print(dest.name, row, flush=True)
            require(clip.inspect(src) == files, 'changed chart')
    require(libraries == {k: digest(lib) for k, lib in libs.items()}, 'changed runtime')
    clean = all(r['clean'] for r in rows if r['build'] == 'current')
    summary = {'schema': 1, 'clean': clean, 'libraries': libraries, 'rows': rows}
    (args.output / 'validation.json').write_text(json.dumps(summary, indent=2) + '\n')
    return 0 if clean else 1


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('bin', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--dlss', type=Path)
    parser.add_argument('--fsr4', type=Path)
    parser.add_argument('--before', type=Path, help='compare the previous adapters on identical input')
    raise SystemExit(main(parser.parse_args()))
