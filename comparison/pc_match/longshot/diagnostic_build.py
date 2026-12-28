"""Create a private desktop-only signal substitution worker in fresh scratch space."""
from pathlib import Path
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile

from instrument import HERE, digest, require
from isolated import local, plain

sys.path.insert(0, str(HERE.parent))
from build import tree


def edit(src, key, value):
    require(src.count(key) == 1, 'expected exactly one desktop replay anchor ' + key[:64])
    return src.replace(key, value)


def instrument(src):
    acc = src / 'compositor/jsr_acc.h'
    key = 'static int jsr_acc_any_ensure(void) {'
    code = edit(acc.read_text(), key,
                'static VkDescriptorSetLayout probe_dsl;\nstatic VkDescriptorSet probe_ds;\n' + key)
    code = edit(code, '#include "jsr_post_frag.h"',
                '#include "jsr_post_frag.h"\n#include "probe_frag.h"\nstatic unsigned probe_level;')
    key = '    if (g_acc_prog.post) {'
    code = edit(code, key, """    if (probe_level) {
        p[ACC_POST].code = probe_frag_code;
        p[ACC_POST].size = sizeof(probe_frag_code);
    }
""" + key)
    code = edit(code, 'g_acc_prog.dsl, g_zsr.dsl, g_dsl}, 3,',
                'g_acc_prog.dsl, g_zsr.dsl, g_dsl, probe_dsl}, 4,')
    key = 'ds, any ? 1 : 0, any);'
    code = edit(code, key, key + """
    if (any) g_vk.CmdBindDescriptorSets(cmd, VK_PIPELINE_BIND_POINT_GRAPHICS, pl, 3, 1, &probe_ds, 0, NULL);""")
    acc.write_text(code)
    replay = src / 'temporal_bench/chain_replay.c'
    code = edit(replay.read_text(), 'static float half(', '#include "diagnostic.h"\nstatic float half(')
    code = edit(code, '    struct jsr_img scene;', '    probe_open(w, h, ow, oh);\n    struct jsr_img scene;')
    key = '        vkp_effects_input_begin(cmdb, 0);'
    code = edit(code, key, '        probe_next(f);\n' + key)
    key = '    release_mapped_buffer(ub, um);'
    replay.write_text(edit(code, key, '    probe_close(dev);\n' + key))
    shader = src / 'compositor/jsr_acc.frag'
    key = '#include "jsr_post.glsl"'
    code = edit(shader.read_text(), key, key + '\n#include "diagnostic.glsl"')
    key = '    vec2 F = texelFetch(u_flow, cell, 0).xy;'
    code = edit(code, key, key + """
    uint gate = probe.signals >> 13u;
    bool substitute = (probe.signals & 1u) != 0u && (probe.signals & 448u) == 0u &&
                      (gate == 0u || gate == 7u || gate == 12u);
    vec2 exactFlow = (probe.signals & 1u) != 0u ? probe_flow(false, gl_FragCoord.xy) : F;
    if (substitute) F = exactFlow;""")
    key = '    vec4 M4 = texture(u_hist, uh);'
    code = edit(code, key, '    if ((probe.signals & 64u) != 0u || gate == 9u) uh = uv + exactFlow * kh;\n' + key)
    code = edit(code, 'fh = fract(F)', 'fh = fract((probe.signals & 128u) != 0u || gate == 9u ? exactFlow : F)')
    key = '    mediump float cnt = max(B.w * NMAX - NONE, 0.);'
    code = edit(code, key, key + """
    if (probe_reject(F)) {
        cnt = 0.;
        world = 0.;
        calm = 0.;
    }""")
    key = '    mediump float f2 = min(dot(F, F), 90.);'
    code = edit(code, key, key + """
    mediump float exact2 = min(dot(exactFlow, exactFlow), 90.);
    if (gate == 1u || gate == 3u) f2 = exact2;""")
    code = edit(code, 'dot(gradient, F)', 'dot(gradient, gate == 6u ? exactFlow : F)')
    key = '    if (pc.cfg.w > .5 && world > .001 && calm < .5 && f2 > 0.25) {'
    code = edit(code, key, """    if (gate == 3u) f2 = min(dot(F, F), 90.);
    bool enter = gate == 2u || gate == 8u || gate == 9u || gate == 11u;
    if (pc.cfg.w > .5 && world > .001 && calm < .5 && (enter ? exact2 : f2) > 0.25) {""")
    key = '        vec2 old = textureLod(u_lastflow, uv + F * kh, 0.).xy;'
    code = edit(code, key, key + """
        if ((substitute && gate == 0u) || gate == 13u) old = probe_flow(true, gl_FragCoord.xy + F);
        if (gate == 12u || gate == 14u) old = F;
        if (gate == 15u) {
            vec2 size = vec2(textureSize(u_lastflow, 0));
            ivec2 point = ivec2(clamp(floor((uv + F * kh) * size), vec2(0.), size - 1.));
            old = texelFetch(u_lastflow, point, 0).xy;
        }
        if (gate == 16u) old = mix(old, F, smoothstep(.24, 1.75, length((old-F)*rsz)));""")
    key = '        float mismatch = length(v1 - v0);'
    code = edit(code, key, key + """
        if (gate == 5u) mismatch = length((probe_flow(true, gl_FragCoord.xy + exactFlow) - exactFlow) * rsz);""")
    code = edit(code, '        float stable = 1. - smoothstep(.24, 1.75, mismatch);', """
        if (gate == 17u) mismatch = 0.;
        if (gate == 18u) v1 = v0;
        float stable = 1. - smoothstep(.24, 1.75, mismatch);""")
    code = edit(code, 'smoothstep(2.25, 16.0, f2)', 'smoothstep(2.25, 16.0, gate == 10u ? exact2 : f2)')
    code = edit(code, 'float vv = dot(F, F);', 'float vv = gate == 6u ? dot(exactFlow, exactFlow) : dot(F, F);')
    code = edit(code, 'smoothstep(.001, .015, f2)', 'smoothstep(.001, .015, gate == 4u ? exact2 : f2)')
    # Deliberately after mismatch and stable, so correcting only the three
    # donor positions has no effect on the velocity gate or its confidence.
    key = '        vec2 p0 = src + move;'
    code = edit(code, key, """        if ((probe.signals & 256u) != 0u || gate == 8u || gate == 9u || gate == 11u) {
            v0 = exactFlow * rsz;
            v1 = gate == 11u ? v0 : probe_flow(true, gl_FragCoord.xy + exactFlow) * rsz;
        }
""" + key)
    shader.write_text(code)


def build(src, cpp, tools, out, expected):
    for path in (src, cpp, tools, out.parent):
        local(path)
        require(path == path.resolve() and not out.is_relative_to(src) and not out.is_relative_to(cpp),
                'use direct paths outside the product source')
    require(out.parent.stat().st_uid == os.getuid() and not out.parent.stat().st_mode & 0o077,
            'expected an owner-only working area')
    out.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        comp = shutil.copytree(src / 'compositor', work / 'compositor')
        bench = work / 'temporal_bench'
        bench.mkdir()
        for name in ('chain_replay.c', 'build_chain.sh'):
            shutil.copy(plain(src / 'temporal_bench' / name), bench)
        (work / 'npu_sr').mkdir()
        shutil.copy(plain(src / 'npu_sr/zsr_npu_proto.h'), work / 'npu_sr')

        def make(name):
            subprocess.run(['sh', bench / 'build_chain.sh', cpp, out / name], check=True,
                           env=dict(os.environ, ZERO_POST_MOTION='1', LIVE_REPLAY='0', REPLAY_DRIVER='0'))
            return digest(out / name)

        def compile_shader():
            binary = work / 'post.spv'
            subprocess.run([tools / 'glslc', '-O', '-DJSR_ANY=1', '-DJSR_POST=1',
                            comp / 'jsr_acc.frag', '-o', binary], check=True)
            subprocess.run([tools / 'spirv-val', '--target-env', 'vulkan1.0', binary], check=True)
            return binary.read_bytes()

        control = make('control')
        require(control == expected, 'copied replay does not reproduce the nominated executable')
        header = comp / 'jsr_post_frag.h'
        original = b''.join(struct.pack('<I', int(v, 16))
                            for v in re.findall(r'0x([0-9a-fA-F]+)u', header.read_text()))
        require(compile_shader() == original, 'original shader does not match the recorded SPIR-V')
        provenance = {'control': control, 'shader': digest(work / 'post.spv'),
                      'compiler': digest(tools / 'glslc'), 'validator': digest(tools / 'spirv-val'),
                      'source': tree(work),
                      'probe_files': {name: digest(HERE / name) for name in
                                      ('diagnostic.h', 'diagnostic.glsl', 'diagnostic_build.py')}}
        shutil.copy(HERE / 'diagnostic.h', bench)
        shutil.copy(HERE / 'diagnostic.glsl', comp)
        instrument(work)
        modified = compile_shader()
        require(modified != original, 'missing substitution shader')
        words = [f'0x{word:08x}u,' for word, in struct.iter_unpack('<I', modified)]
        (comp / 'probe_frag.h').write_text('static const uint32_t probe_frag_code[] = {\n' +
                    '\n'.join(' '.join(words[i:i+8]) for i in range(0, len(words), 8)) + '\n};\n')
        provenance.update(worker=make('probe'), modified=digest(work / 'post.spv'))
        require(provenance['worker'] != control, 'missing diagnostic instrumentation')
        return provenance
