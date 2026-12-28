#!/usr/bin/env python3
"""Audit a full recapture when a reference or provider stream has changed."""
from argparse import ArgumentParser
import json
from pathlib import Path

from build import digest
from clips import require


def audit(original, redraw):
    before, after = (json.loads(p.read_text()) for p in (original, redraw))
    for key in ('schema', 'settings', 'build', 'textures', 'driver', 'sources'):
        require(before[key] == after[key], 'changed ' + key)
    require(before['complete'] and after['complete'], 'incomplete redraw')
    for key in ('reference', 'results'):
        require(before[key].keys() == after[key].keys(), 'different ' + key)
    changed = {name: [value, after['reference'][name]] for name, value in before['reference'].items()
               if value != after['reference'][name]}
    report = dict(original_report_sha256=digest(original), redraw_report_sha256=digest(redraw),
                  changed_references=changed, identical_outputs=[], changed_outputs={})
    for name, a in sorted(before['results'].items()):
        b = after['results'][name]
        for x, y in zip(a['segments'], b['segments'], strict=True):
            for field in x.keys() | y.keys():
                if field not in ('gpu_us', 'rgba_sha256'):
                    require(x[field] == y[field], 'changed provider context ' + name + ' ' + field)
        if a['sha256'] == b['sha256']:
            report['identical_outputs'].append(name)
        else:
            rows = []
            for result in (a, b):
                rows.append(dict(sha256=result['sha256'], **{key: result['settled'][key]
                                 for key in ('mae', 'psnr', 'flicker', 'severe_ppm', 'linear_rmse')}))
            report['changed_outputs'][name] = rows
    return report


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('original', type=Path)
    p.add_argument('redraw', type=Path)
    args = p.parse_args()
    print(json.dumps(audit(args.original, args.redraw), indent=2, sort_keys=True))
