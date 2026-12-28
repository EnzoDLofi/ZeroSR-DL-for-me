"""Replace the replay's resolved motion with visible engine vectors. Never a deployable worker."""
import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from build import HERE, SR, digest, tree
from clips import Clip, require
from measure import measure

SCENES = ('turbine-pan', 'turbine-walk', 'station-pan', 'station-walk')
ARMS = ('unchanged', 'empty', 'copy', 'small', 'large', 'moving', 'visible')
CONTROL = HERE / 'flow_intervention.h'
WARM = 12
REPLACED = 14
FIELDS = ('psnr', 'flicker', 'severe_ppm', 'matched_hf_rmse', 'lost_fraction', 'linear_rmse')


def substitute(text, old, new):
    require(text.count(old) == 1, 'missing or ambiguous replay location ' + old)
    return text.replace(old, new)


def prepare(temp, source):
    """Instrument only copied sources. Fail before compiling a stale layout."""
    for part in ('compositor', 'temporal_bench', 'layer', 'npu_sr'):
        (temp / part).mkdir()
    for name in ('chain_replay.c', 'build_chain.sh'):
        shutil.copyfile(source / 'temporal_bench' / name, temp / 'temporal_bench' / name)
    for h in (source / 'compositor').glob('*.h'):
        shutil.copyfile(h, temp / 'compositor' / h.name)
    for header in ('npu_sr/zsr_npu_proto.h', 'layer/jitter_shm.h'):
        shutil.copyfile(source / header, temp / header)
    acc = temp / 'compositor/jsr_acc.h'
    text = acc.read_text()
    require('ACC_POST_FMT[5] = {VK_FORMAT_R16G16_SFLOAT,' in text, 'changed vector encoding')
    usage = 'VK_IMAGE_USAGE_TRANSFER_SRC_BIT) != 0) return 0;'
    text = substitute(text, usage, 'VK_IMAGE_USAGE_TRANSFER_DST_BIT | ' + usage)
    start = 'static int jsr_acc_targets('
    text = substitute(text, start, 'static void substitute_flow(VkCommandBuffer, VkImage, unsigned, unsigned);\n' + start)
    half = '        ACC_RUN(ACC_HALF, t->f.half[w], m->flow[w], t->half[b][head]);'
    acc.write_text(substitute(text, half, half + '\n        if (t->c.post_ready) '
                              'substitute_flow(cmd, m->flow[w].img, m->flow[w].w, m->flow[w].h);'))
    bench = temp / 'temporal_bench'
    shutil.copyfile(CONTROL, bench / CONTROL.name)
    main = bench / 'chain_replay.c'
    text = main.read_text()
    for old, call in (
        ('int main(int argc, char **argv) {', '#include "flow_intervention.h"'),
        ('    VkBuffer hb = VK_NULL_HANDLE;', '    open_observation(w, h);'),
        ('        vkp_effects_input_begin(cmdb, 0);', '        read_observation();'),
        ('    release_mapped_buffer(ub, um);', '    close_observation();'),
    ):
        text = substitute(text, old, call + '\n' + old)
    # A low-priority Lavapipe process can wait behind a full host test suite.
    main.write_text(text.replace('5000000000ull', '60000000000ull'))
    return bench / 'build_chain.sh'


def sources(source, cpp):
    names = ('temporal_bench/chain_replay.c', 'temporal_bench/build_chain.sh',
             'npu_sr/zsr_npu_proto.h', 'layer/jitter_shm.h')
    return {'replay': {n: digest(source / n) for n in names}, 'headers': tree(source / 'compositor', '*.h'),
            'driver': {n: tree(cpp / n) for n in ('waylandcomp/src', 'waylandcomp/generated', 'shaders')},
            'study': {n: digest(HERE / n) for n in ('flow_control.py', 'flow_intervention.h',
                                                   'metrics.cpp', 'measure.py', 'clips.py', 'build.py')}}


def build(source, cpp, out):
    env = dict(os.environ, LIVE_REPLAY='0', REPLAY_DRIVER='0', ZERO_POST_MOTION='1', TMPDIR=str(out))
    before = sources(source, cpp)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        patch = prepare(Path(tmp), source)
        for script, name in ((source / 'temporal_bench/build_chain.sh', 'ordinary'), (patch, 'diagnostic')):
            subprocess.run(['sh', script, cpp, out / name], check=True, env=env)
    subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++17', '-O2', HERE / 'metrics.cpp',
                    '-o', out / 'metrics'], check=True, env=env)
    require(sources(source, cpp) == before, 'source drift during replay build')
    return before


def hashes(out):
    return {key: digest(out / key) for key in ('ordinary', 'diagnostic', 'metrics')}


def expand(archive, scene, temp):
    """Only published development shots. Never use a game take or export depth to a worker."""
    require(scene in SCENES, 'unrecognized development camera')
    family = scene.split('-')[0]
    evidence = HERE / 'evidence' / family / 'provenance.json'
    record = json.loads(evidence.read_bytes())['captures'][scene]
    src, = record['sources']['rgss']
    clip = Clip(**src['clip'])
    require(clip.pattern == 'rgss' and clip.frames == 24 and clip.fps == 30 and
            clip.iw % 16 == clip.ih % 16 == 0 and (clip.iw * 3, clip.ih * 3) == (clip.ow * 2, clip.oh * 2),
            'expected 24 RGSS frames at 1.5x')
    if family == 'turbine':
        case = archive / 'cycles-v2' / scene
        require(digest(case / 'index.json') == record['engine']['index_sha256'], 'unknown Cycles receipt')
        paths = (case / 'rgss', case / 'reference')
    else:
        case = archive / 'station-cache' / scene
        require(digest(case / 'report.json') == record['report_sha256'], 'unknown station receipt')
        paths = (case, case)
    images = temp / 'input'
    target = temp / 'reference'
    images.mkdir()
    target.mkdir()
    files = {}
    for key in ('ledger.txt', 'in.rgba', 'truth.rgba', 'truth.rgb16f', 'flow.bin', 'instance.u32', 'id.bin'):
        ref = key in record['reference']
        files[key] = (record['reference'] if ref else src['files'])[key]
        path = (target if ref else images) / key
        with path.open('xb') as handle:
            subprocess.run(['zstd', '-qdc', paths[ref] / (key + '.zst')], check=True, stdout=handle)
        require(digest(path) == files[key], 'development stream changed ' + key)
    return clip, images, target, files


def state_flow(state, clip):
    """One half-resolution plane per submitted source, after four tile planes."""
    cols, rows = clip.iw // 2, clip.ih // 2
    offset = ((cols + 7) // 8) * ((rows + 7) // 8) * 32
    plane = rows * cols * 4
    stride = offset + 3 * plane
    require(state.stat().st_size == stride * clip.frames, 'bad state stride')
    packed = np.memmap(state, 'u1', mode='r', shape=(clip.frames, stride))
    field = packed[:, offset:offset + plane].view('<f2').reshape(clip.frames, rows, cols, 2)
    require(np.isfinite(field).all(), 'nonfinite replay motion')
    return field


def replacement(mode, base, projected, current_id, last_id, current_class, last_class):
    """Use one centre per 3×3 output block. Keep the baseline wherever the correspondence test fails."""
    height, width = current_id.shape
    require(mode in ARMS[3:] and last_id.shape == last_class.shape == current_class.shape == current_id.shape
            and projected.shape == (height, width, 2) and (height, width) == tuple(i * 3 for i in base.shape[:2])
            and base.shape[-1] == 2, 'bad vector experiment shape or arm')
    y, x = np.mgrid[1:height:3, 1:width:3]
    gt = projected[y, x].astype('f')
    valid = np.isfinite(gt).all(axis=2) & (np.abs(gt).max(axis=2) < 100.)
    px, py = np.rint(np.where(valid[..., None], gt, 0.)).astype('i').transpose(2, 0, 1)
    px += x
    py += y
    valid &= (px >= 0) & (px < width) & (py >= 0) & (py < height)
    px, py = px.clip(0, width - 1), py.clip(0, height - 1)
    valid &= (current_id[y, x] == last_id[py, px]) & (current_class[y, x] == last_class[py, px])
    if mode == 'moving':
        valid &= (base.astype('f') ** 2).sum(axis=2) > .25
    if mode in ('large', 'small'):
        large = np.abs(gt - base.astype('f')).max(axis=2) > 1.2
        valid &= large if mode == 'large' else ~large
    return np.where(valid[..., None], gt, base).astype('<f2'), int(valid.sum())


def make_plane(arm, base, clip, ref, path):
    shape = (clip.frames, clip.oh, clip.ow)
    flow = np.memmap(ref / 'flow.bin', '<f2', 'r', shape=shape + (2,))
    ids = np.memmap(ref / 'instance.u32', '<u4', 'r', shape=shape)
    category = np.memmap(ref / 'id.bin', 'u1', 'r', shape=shape)
    applied = 0
    with path.open('xb') as stream:
        for i, plane in enumerate(base):
            if i >= clip.frames - REPLACED and arm != 'copy':
                plane, count = replacement(arm, plane, flow[i], ids[i], ids[i-1], category[i], category[i-1])
                applied += count
            plane.tofile(stream)
    return applied


def validate(log, injected):
    require('Inserted device layer "VK_LAYER_KHRONOS_validation"' in log,
            'loader did not confirm the validation device layer')
    require(not any(mark in log for mark in ('SYNC-HAZARD', 'Validation Error', 'VUID-', 'ERROR | LAYER')),
            'validation or loader failure')
    rows = [[int(i) for i in line.split()[1:]] for line in log.splitlines() if line.startswith('state_frame ')]
    expected = [[i, i, i % 4, 1, int(i >= 7), int(i >= 8), int(i >= 10)] for i in range(24)]
    require(rows == expected, 'changed source identity, vote or motion run')
    count = re.findall(r'^diagnostic_flow (.*)$', log, re.M)
    require(count == ([str(REPLACED)] if injected else []), 'substitution count changed')


def run(out, folder, arm, clip, images, ref, base, case):
    stream = folder / 'proposals.bin'
    display = folder / 'out.rgba'
    state = folder / 'state'
    exe = out / ('ordinary' if arm == 'unchanged' else 'diagnostic')
    args = [exe, images / 'in.rgba', images / 'ledger.txt', display,
            f'size={clip.iw}x{clip.ih}', f'out={clip.ow}x{clip.oh}', 'temporal=1', 'grid=any',
            'sharp=0.0', 'ms=33', 'post_motion=1', 'state=state']
    env = dict(os.environ, VK_LOADER_DEBUG='layer', VK_INSTANCE_LAYERS='VK_LAYER_KHRONOS_validation',
               VK_LAYER_ENABLES='VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT')
    env.pop('ZERO_DIAGNOSTIC_FLOW', None)
    changed = 0
    if arm not in ('unchanged', 'empty'):
        changed = make_plane(arm, base, clip, ref, stream)
        env['ZERO_DIAGNOSTIC_FLOW'] = str(stream)
    result = subprocess.run(args, cwd=folder, env=env, text=True, capture_output=True)
    log = result.stderr + '\n' + result.stdout
    (case / (arm + '.log')).write_text(log)
    result.check_returncode()
    injected = 'ZERO_DIAGNOSTIC_FLOW' in env
    validate(log, injected)
    field = state_flow(state, clip)
    if injected:
        submitted = np.memmap(stream, '<f2', 'r', shape=field.shape)
        require(np.array_equal(field, submitted), 'actual replay vectors differ from submitted diagnostic planes')
    rows = case / (arm + '.jsonl')
    scores = measure(out / 'metrics', ref, display, clip, WARM, rows)['settled']
    return dict(display=digest(display), state=digest(state), rows=digest(rows), scores=scores,
                inserted=REPLACED if injected else 0, eligible=changed, cells=field[0].size//2 * REPLACED,
                plane=digest(stream) if injected else None)


def check(values):
    require(set(values) == set(ARMS), 'missing intervention')
    baseline = values['unchanged']
    for arm in ('empty', 'copy'):
        for attr in ('display', 'state', 'rows', 'scores'):
            require(values[arm][attr] == baseline[attr], 'control differs on ' + attr)
    a, b, all_cells = [values[k]['eligible'] for k in ('small', 'large', 'visible')]
    require(min(a, b) > 0 and a + b == all_cells <= baseline['cells'], 'incomplete motion partition')
    require(0 < values['moving']['eligible'] <= all_cells, 'invalid moving cells')
    for k in ARMS[3:]:
        require(values[k]['display'] != baseline['display'], 'unchanged intervention ' + k)
    return {arm: {k: values[arm]['scores'][k] - baseline['scores'][k] for k in FIELDS} for arm in ARMS[3:]}


def execute(args):
    out, source, cpp = args.output.resolve(), args.source.resolve(), args.cpp.resolve()
    out.mkdir(mode=0o700)
    inputs = build(source, cpp, out)
    binaries = hashes(out)
    results = {}
    for scene in SCENES:
        case = out / scene
        case.mkdir()
        with tempfile.TemporaryDirectory(dir=case) as temp:
            root = Path(temp)
            clip, images, ref, streams = expand(args.archive.resolve(), scene, root)
            values = {}
            base = None
            for arm in ARMS:
                with tempfile.TemporaryDirectory(dir=root) as run_dir:
                    folder = Path(run_dir)
                    item = run(out, folder, arm, clip, images, ref, base, case)
                    values[arm] = item
                    if arm == 'unchanged':
                        base = state_flow(folder / 'state', clip).copy()
                    print(scene, arm, item['display'][:12], round(item['scores']['psnr'], 5), flush=True)
            for key, sha in streams.items():
                require(digest((images if key in ('ledger.txt', 'in.rgba') else ref) / key) == sha,
                        'source changed during replay')
            results[scene] = dict(streams=streams, arms=values, changes=check(values))
    require(inputs == sources(source, cpp) and binaries == hashes(out), 'input or executable changed')
    report = out / 'diagnostic.json'
    report.write_text(json.dumps(dict(schema=1, inputs=inputs, executables=binaries, scenes=results),
                                 indent=2, sort_keys=True, allow_nan=False) + '\n')
    print('Verified motion intervention', digest(report))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('cpp', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--source', type=Path, default=SR)
    execute(parser.parse_args())
