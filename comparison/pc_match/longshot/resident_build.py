"""Build a private sustained pilot probe, checking the original binaries before instrumentation."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from holdout import owner, write
from instrument import HERE, digest, require
from isolated import local, plain
from split import one_cpu

BENCH = HERE.parent
FILES = ('resident_build.py', 'resident.h', 'resident_zero.inc', 'resident_probe.h',
         'resident_vendor.cpp', 'resident_cpu.h', '../replay.cpp', '../dlss.h', '../fsr4_vk.h')


def stamps():
    return {k: digest(HERE / k) for k in FILES}


def swap(src, old, new):
    require(src.count(old) == 1, 'different replay source around ' + old[:45])
    return src.replace(old, new)


def splice(src, start, end, replacement):
    require(src.count(start) == src.count(end) == 1 and src.index(start) < src.index(end),
            'different replay structure')
    return src[:src.index(start)] + replacement + src[src.index(end):]


def zero(work, a):
    src = a.src
    comp = work / 'compositor'
    shutil.copytree(src / 'compositor', comp)
    bench = work / 'temporal_bench'
    bench.mkdir()
    for name in ('chain_replay.c', 'build_chain.sh'):
        shutil.copy(plain(src / 'temporal_bench' / name), bench)
    (work / 'npu_sr').mkdir()
    shutil.copy(plain(src / 'npu_sr/zsr_npu_proto.h'), work / 'npu_sr')

    def build(out, enable):
        env = dict(PATH='/usr/bin', TMPDIR=str(work), ZERO_POST_MOTION=str(int(enable)),
                   LIVE_REPLAY='0', REPLAY_DRIVER='0')
        subprocess.run(['/bin/sh', bench / 'build_chain.sh', a.chain, out], env=env, check=True)
        return digest(out)

    arms = (('trial', a.trial, True), ('baseline', a.baseline, False))
    originals = {}
    for name, folder, enabled in arms:
        exe = work / (name + '-original')
        originals[name] = build(exe, enabled)
        require(originals[name] == digest(plain(folder / 'zero')), 'original Zero binary mismatch')
    shutil.copy(HERE / 'resident.h', bench)
    shutil.copy(HERE / 'resident_probe.h', comp)
    shutil.copy(HERE / 'resident_zero.inc', bench)
    hook = comp / 'jitter_sr_hook.h'
    text = hook.read_text()
    point = 'static int jsr_read_shm(struct jitter_shm_state *out) {'
    text = swap(text, point, '#include "resident_probe.h"\n' + point)
    text = swap(text, '&& jsr_read_shm(&shm);', '&& rz_shm(&shm);')
    text = swap(text, 'g_probe_arm_draws[slot_idx], g_probe_ptr[slot_idx],',
                'g_probe_arm_draws[slot_idx], rz_probe(g_probe_ptr[slot_idx], g_probe_arm_fidx[slot_idx]),')
    mark = 'g_vk.CmdCopyImageToBuffer(cmd, hi->img, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, g_probe_buf[g_probe_wr]'
    text = swap(text, mark, 'if (!rz_shadow_probe()) ' + mark)
    hook.write_text(text)
    path = bench / 'chain_replay.c'
    text = path.read_text()
    point = '#define clock_gettime sim_clock'
    text = swap(text, point, '#include "vk_loader.h"\n#include "resident.h"\n' + point)
    point = 'vkGetDeviceQueue(dev, qf, 0, &queue);'
    text = swap(text, point, point + '\n    rz.gpu = pd; rz.mask = UINT64_MAX >> (64 - qp[qf].timestampValidBits);'
                '\n    printf("gpu %u %u %u %s\\n", p.vendorID, p.deviceID, p.driverVersion, p.deviceName);')
    text = splice(text, '    VkBuffer ub, rb;', '    VkDevice dev = g_dev;',
                  '    rz_init(g_dev, rz.gpu, queue, cmdb, rz.mask, tick);\n'
                  '#if ZERO_POST_MOTION\n    const int rz_requested = 1;\n'
                  '#else\n    const int rz_requested = 0;\n#endif\n#include "resident_zero.inc"\n')
    text = splice(text, '    OK(vkDeviceWaitIdle(dev));', '    vkp_effects_destroy();',
                  '    OK(vkDeviceWaitIdle(dev));\n')
    if a.cpu_test:
        text = '#define RZ_CPU_TEST 1\n' + text
    path.write_text(text)
    for name, _, enabled in arms:
        build(a.output / name, enabled)
    return originals


def vendors(work, a):
    for key in ('resident.h', 'resident_vendor.cpp', 'resident_cpu.h'):
        shutil.copy(HERE / key, work)
    text = (BENCH / 'replay.cpp').read_text()
    opts = ['/usr/bin/c++', '-std=c++17', '-O2', '-Wall', '-Wextra', '-Wno-missing-field-initializers']

    def compile_one(out, source, flags, libraries=()):
        subprocess.run([*opts, *flags, source, '-o', out, *libraries, '-lvulkan', '-ldl', '-pthread'],
                       check=True, env={'PATH': '/usr/bin', 'TMPDIR': str(work)})

    if a.cpu_test:
        text = swap(text, '#include "fsr4_vk.h"', '#include "resident_cpu.h"')
        (work / 'replay.cpp').write_text(text)
        compile_one(a.output / 'cpu-test', work / 'resident_vendor.cpp', ['-DZERO_FSR4', '-DRZ_CPU_TEST'])
        return {}
    (work / 'replay.cpp').write_text(text)
    for header in ('dlss.h', 'fsr4_vk.h'):
        data = (BENCH / header).read_text()
        if header == 'fsr4_vk.h':
            data = swap(data, 'setenv("FSR4_VK_EXTENSIVE_LOG", "1", 1);',
                        'setenv("FSR4_VK_EXTENSIVE_LOG", "0", 1);')
        (work / header).write_text(data)
    originals = {}
    expected = json.loads((BENCH / 'evidence/transitions/provenance.json').read_text())['build']
    for name, include, links in [('dlss', a.ngx / 'include', [a.ngx / 'lib/libnvsdk_ngx.a']),
                                 ('fsr4', a.ffx, [])]:
        flags = ['-DZERO_' + name.upper(), '-isystem', include]
        exe = work / (name + '-original')
        compile_one(exe, BENCH / 'replay.cpp', flags, links)
        originals[name] = digest(exe)
        require(originals[name] == expected[name], 'different archived ' + name + ' worker')
        compile_one(a.output / name, work / 'resident_vendor.cpp', flags, links)
    return originals


def build(a):
    owner(a.output.parent)
    for p in (a.src, a.chain, a.trial, a.baseline, *(() if a.cpu_test else (a.ngx, a.ffx))):
        local(p)
        require(p == p.resolve() and not a.output.is_relative_to(p), 'use separate direct local paths')
    a.output.mkdir(mode=0o700)
    inputs = stamps()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        controls = zero(work, a)
        controls.update(vendors(work, a))
    require(inputs == stamps(), 'changed profiler sources')
    keys = ['baseline', 'trial', *(['cpu-test'] if a.cpu_test else ['dlss', 'fsr4'])]
    data = {'schema': 1, 'original': controls, 'cpu_test': a.cpu_test, 'sources': inputs,
            'workers': {k: digest(plain(a.output / k)) for k in keys}}
    return write(a.output / 'build.json', data)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for name in ('src', 'chain', 'trial', 'baseline', 'output'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--ngx', type=Path)
    parser.add_argument('--ffx', type=Path)
    parser.add_argument('--cpu-test', action='store_true')
    args = parser.parse_args()
    require(args.cpu_test or (args.ngx and args.ffx), 'supply both local SDK paths')
    os.umask(0o077)
    one_cpu()
    print('Built and matched resident controls', build(args))
