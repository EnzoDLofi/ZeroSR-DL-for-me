"""Recheck a completed private comparison and emit only its numerical receipt."""
import argparse
import json
import re
from pathlib import Path

from compare import source_info, summary, verify_image
from instrument import HERE, digest, require
from pack import inspect, provider_receipt, verify_run
from score_zero import confidence


def receipts(run, source, replay):
    outer, inner = verify_run(run)
    take, clip = source_info(source)
    capture = run / 'cache/capture'
    pattern, rows = inspect(capture)
    log = run / 'cache/provider.log'
    provider = provider_receipt(log, len(rows))
    require(provider == take['provider_log'] and take['outer_sha256'] == digest(run / 'outer.json') and
            take['inner_sha256'] == digest(run / 'cache/isolated.json') and
            pattern == outer['pattern'] == take['requested'] and len(rows) == clip.frames and
            all(all(v == saved[k] for k, v in original.items())
                for original, saved in zip(rows, take['measured'], strict=True)), 'private packet mismatch')
    report = json.loads((replay / 'report.json').read_text())
    metrics = report['metrics']
    tools = report['build']['bin_sha256']
    table = replay / 'consistency.csv'
    arm_names = ['active']
    if pattern in ('rgss', 'off'):
        arm_names += ['spatial']
    if pattern == 'rgss':
        arm_names += ['zero', 'center']
    arm_names += ['dlss', 'fsr4']
    require(report['complete'] and report['truth'] is None and report['source'] == digest(source / 'take.json')
            and 2 <= report['repeats'] <= 3 and report['label'] == pattern and metrics['order'] == arm_names
            and metrics['source'] == digest(HERE / 'consistency.cpp') and
            metrics['binary'] == digest(replay / 'consistency') and metrics['csv'] == digest(table) and
            metrics['luma'] == summary(table, arm_names, clip) and
            report['active_sha256'] == take['input']['active.rgba'], 'different replay or mask')
    model = report['arms']['fsr4']
    ngx = report['arms']['dlss']
    require(ngx['library']['binary_sha256'] == take['runtime'] and
            model['model']['passes_per_trace'] == 12 and model['model']['profile'] == 'exact' and
            model['library']['payloads_verified'] == 618, 'different runtime')
    images = {'active': report['active_sha256']}
    for name in arm_names[1:]:
        arm = report['arms'][name]
        if name == 'center':
            stream = replay / 'center.rgba'
        else:
            require(arm['confirmed'] == [arm['rgba_sha256']] * (report['repeats'] - 1), 'repeat mismatch')
            stream = replay / name / 'out.rgba'
        images[name] = verify_image(stream, clip)
        require(images[name] == arm['rgba_sha256'], 'output changed')
    controller = None
    if 'zero' in arm_names:
        arm = report['arms']['zero']
        require(arm['temporal'] and arm['grid'] == 'any' and arm['sharp'] == 0, 'different setup')
        controller = {'locked_frames': arm['locked_total'][-1], 'voted': arm['voted'],
                      'phase_vote': confidence(replay / 'zero/stdout.txt')}

    def span(key):
        values = [row[key] for row in take['measured']]
        return [min(values), max(values)]

    text = log.read_text(errors='replace')
    native = re.search(r"NVIDIA DLSS draws the game's upscale: (\d+)x(\d+) -> (\d+)x(\d+)", text)
    size = [clip.iw, clip.ih, clip.ow, clip.oh]
    require(native and list(map(int, native.groups())) == size, 'different in-game provider path')
    skips = list(re.finditer(r'left out: its compute pipelines? (?:is|are) still compiling', text))
    marker = text.find('ZERO_LS waiting pass=')
    # The renderer limits its debug prints. Absence of a log is weak evidence.
    skip_status = {'logged': len(skips), 'after_first_wait_marker':
                   sum(m.start() > marker for m in skips) if marker >= 0 else None}
    fields = ('serial', 'picture', 'actors', 'near', 'far', 'fov', 'nonzero_motion_ppm',
              'clipped_input_channels', 'clipped_output_channels')
    return {'schema': 1, 'truth': None, 'pattern': pattern, 'frames': clip.frames, 'size': size,
            'nominal_fps': clip.fps, 'skip': outer['skip'], 'actual_ranges': {k: span(k) for k in fields},
            'padded': rows[0]['padded'], 'vk_format': rows[0]['fmt'],
            'live_history': bool(take['live_history']), 'repeats': report['repeats'],
            'provider': provider, 'compute_omissions': skip_status, 'controller': controller,
            'verified_files': outer['verified_files'], 'jobs': inner['jobs'],
            'peak_sampled_bytes': inner['max_resident_bytes'], 'loopback_only': inner['loopback_only'],
            'read_only': inner['content_read_only'], 'active_runtime': inner['active_runtime'],
            'graceful': inner['graceful'], 'fsr_dispatches_traced': model['model']['traced'],
            'workers': {name: tools[name] for name in ('zero', 'dlss', 'fsr4', 'recenter')},
            'runtime_sha256': {'dlss': take['runtime'], 'fsr4': model['library']['binary_sha256']},
            'input': take['input'], 'output': images, 'take_sha256': report['source'],
            'report_sha256': digest(replay / 'report.json'), 'metrics_sha256': metrics['csv'],
            'luma': metrics['luma']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('run', 'source', 'replay', 'receipt'):
        parser.add_argument(field, type=Path)
    opts = parser.parse_args()
    payload = receipts(opts.run, opts.source, opts.replay)
    with opts.receipt.open('x') as dst:
        json.dump(payload, dst, indent=2, sort_keys=True, allow_nan=False)
        dst.write('\n')
    print('PASS private comparison receipt', digest(opts.receipt))
