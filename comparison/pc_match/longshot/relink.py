"""Rebuild two diagnostic translation units in a fresh private directory.

Consumes the owner's existing Linux build cache. Requires exact release inputs
and tools. Never invokes the program or its builder. Keep outputs off-tree.
"""
import argparse
import hashlib
import json
import os
import shlex
import subprocess as sp
from pathlib import Path

from instrument import HERE, HOST, VK, digest, emit, require

VERSION = 'nightly-1227-568c1307'
STATE = 'b2aef46b824d7f3a45a1c444100b8006cab7a8d1e3f46d965563eb2e2a96ac54'
LLVM = {
    'clang': '7d2e4aa619aec1793794c1b0889063135e3edec6ffa57b3ea94d706d837ec554',
    'ld.lld': '9fb1052695d830a371c7d484259d53d7878b122a8c3edc4b6eaaa62e41f0b9f3',
}
COMMAND = {
    HOST: '87b7d6a7808ad994528a2ce50c23320085f08e6d46ed6d61343e639056514c4b',
    VK: '13fb6538576f80394c40042770f64f94981f156e1d3943e150f853e0c2694842',
}
ORIGINAL = {
    'longshot-game': 'a45a3bf68d6e79c6a04c4dfaba27936223c9356ff44c6b634802b1f534789f8f',
    'longshot_vk.so': 'debe626acb03e4637537793f69c80704a353e5eb18653a437bcffafd97b9c574',
}
# The single-thread relink of the host uses the cache's call graph metadata.
# 67,731 profiled text symbols change position, with a net 640 bytes less
# alignment. Pin this control as well as the 556,863 symbol names/types/sizes.
HOST_CONTROL = '50234e204e23daeaa8e2c22147b1cc84ea46154b7c764a7d1cd3a8d8508db3b8'
HOST_SHAPE = '23cf69f805fb0d176eb46bc29e5adccd74a2d4b3ef1fd5d69c1c903be4d3ebc4'
LINKS = {
    HOST: ('longshot-game', 'objs.rsp', 'host_rx_backend.o', 621),
    VK: ('longshot_vk.so', 'vk_objs.rsp', 'vk_vk_temporal.o', 270),
}


def check(path, base, stamp=None):
    require(path.is_relative_to(base) and path.resolve().is_relative_to(base) and path.is_file(),
            f'unexpected file outside the selected cache at {path.name}')
    if stamp is not None:
        s = path.stat()
        require(stamp == [s.st_size, s.st_mtime_ns, s.st_ino], f'cache changed at {path.name}')


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def symbols(path, *flags):
    data = sp.check_output(['nm', '-P', *flags, path], text=True)
    return {s.split()[0]: s.split()[1] for s in data.splitlines()}


def shape(path):
    h = hashlib.sha256()
    count = 0
    with sp.Popen(['nm', '-P', '--defined-only', path], stdout=sp.PIPE) as proc:
        for line in proc.stdout:
            fields = line.split()
            h.update(b' '.join(fields[:2] + fields[3:]) + b'\n')
            count += 1
        require(proc.wait() == 0 and count == 556863, 'incomplete host symbol table')
    return h.hexdigest()


class Builder:
    def __init__(self, source, build, output):
        self.src, self.build, self.out = source.resolve(), build.resolve(), output.resolve()
        self.cache = self.src.parents[1]
        self.tools = self.src / 'tools/llvm/bin'
        require(self.src.parent.name == 'sources' and self.build.parents[1] == self.cache / 'work',
                'expected the pinned Linux cache layout')
        require(not output.exists() and not output.is_symlink() and
                not self.out.is_relative_to(self.cache) and not self.out.is_relative_to(HERE),
                'new off-tree private output required')
        require((self.src / 'VERSION').read_text().strip() == VERSION, 'wrong release')
        for tool, expected in LLVM.items():
            check(self.tools / tool, self.src)
            require(digest(self.tools / tool) == expected, f'unexpected {tool}')
        self.audit_inputs()
        self.out.mkdir(mode=0o700)
        self.env = {'PATH': '/usr/bin', 'LC_ALL': 'C', 'HOME': str(self.out), 'TMPDIR': str(self.out)}

    def canonical(self, text):
        return (text.replace(str(self.build.parent), 'WORK')
                .replace(str(self.src), 'SRC').replace(str(self.cache), 'CACHE'))

    def audit_inputs(self):
        records = []
        for path, item in json.loads((self.build / 'compile_state.json').read_text())['files'].items():
            check(Path(path), self.cache, item['stat'])
            records.append((self.canonical(path), digest(Path(path))))
        require(len(records) == 1930 and sha(json.dumps(sorted(records))) == STATE,
                'source, generated header or SDK input set changed')
        for name, expected in ORIGINAL.items():
            check(self.build / name, self.build)
            require(digest(self.build / name) == expected, f'unexpected baseline {name}')

    def compile(self, name):
        db = json.loads((self.build / 'compile_commands.json').read_text())
        src = self.src / name
        entry, = [e for e in db if e['file'] == str(src)]
        cmd = entry['arguments']
        old = self.build / 'obj' / LINKS[name][2]
        require(all('\n' not in s and '\r' not in s for s in cmd) and
                sha('\n'.join(map(self.canonical, cmd))) == COMMAND[name] and
                cmd[0] == str(self.tools / 'clang') and
                cmd[-5:] == ['-MD', '-c', str(src), '-o', str(old)], 'unexpected compiler options')
        # Drop both the original output and its dependency file. Use the same
        # recorded PGO, optimization, ABI and header choices for both builds.
        base = self.out / ('control-' + old.name)
        new = self.out / old.name
        patched = emit(self.src, name, self.out)
        sp.run([*cmd[:-5], '-c', src, '-o', base], check=True, cwd=self.out, env=self.env)
        require(digest(base) == digest(old), 'baseline object mismatch')
        sp.run([*cmd[:-5], '-iquote', HERE, '-iquote', src.parent, '-c', patched, '-o', new],
               check=True, cwd=self.out, env=self.env)
        require(digest(new) != digest(base), 'empty diagnostic patch')
        return old, new

    def flags(self, name):
        # Keep every Linux filesystem wrapper and every exported bridge symbol.
        exports = symbols(self.build / LINKS[name][0], '-D', '--defined-only')
        wrapper = self.build / 'obj/vk_hos_file_linux.o'
        check(wrapper, self.build / 'obj')
        wrapped = [n[7:] for n in symbols(wrapper, '--defined-only') if n.startswith('__wrap_')]
        require(len(wrapped) == 30, 'wrapper set changed')
        flags = ['-m', 'elf_x86_64', '--threads=1', '--gc-sections', '--eh-frame-hdr', '--hash-style=gnu',
                 *['--wrap=' + n for n in wrapped]]
        if name == VK:
            return flags + ['-shared', '-Bsymbolic']
        require(set(wrapped) <= exports.keys() and len(exports) == 43, 'file bridge missing')
        return flags + ['-pie', '--dynamic-linker=/lib64/ld-linux-x86-64.so.2',
                        *['--export-dynamic-symbol=' + n for n in exports]]

    def link(self, name):
        filename, response, _, count = LINKS[name]
        key = json.loads((self.build / (filename + '.linkkey')).read_text())
        for group in ('linker', 'outputs', 'inputs'):
            for f, stat in key[group]:
                check(Path(f), self.cache, stat)
        require(key['record'] == 2 and key['linker'][0][0] == str(self.tools / 'ld.lld'),
                'linker cache changed')
        libs = {Path(f).name: f for f, _ in key['inputs']}
        require(len(libs) == len(key['inputs']), 'duplicate library')
        objs = [Path(x) for x in shlex.split((self.build / response).read_text())]
        require(len(objs) == count == len(set(objs)), 'object list changed')
        for obj in objs:
            check(obj, self.build / 'obj')
            require(obj.parent == self.build / 'obj' and obj.suffix == '.o' and obj.resolve() == obj,
                    'bad object path')
        old, new = self.compile(name)
        require(old in objs, 'missing target object')
        begin = ([] if name == VK else ['Scrt1.o']) + ['crti.o', 'crtbeginS.o']
        math = ['libm.so.6', '--as-needed', 'libmvec.so.1', '--no-as-needed']
        if name == VK:
            end = ['libnvsdk_ngx.a', *math, 'libstdc++.a', 'libgcc.a', 'libgcc_eh.a']
        else:
            end = ['liblongshot_rs.a', 'libstdc++.a', 'libavcodec.a', 'libswscale.a',
                   'libavutil.a', 'libdav1d.a', *math, 'libgcc_s.so.1']
        end += ['libc.so.6', 'libc_nonshared.a', '--as-needed', 'ld-linux-x86-64.so.2',
                '--no-as-needed', 'crtendS.o', 'crtn.o']
        require(set(libs) == {k for k in begin + end if not k.startswith('--')}, 'link input drift')
        flags = self.flags(name)
        link = [self.tools / 'ld.lld', *flags, *(libs[k] for k in begin)]
        tail = [libs.get(k, k) for k in end]
        control = self.out / ('control-' + filename)
        sp.run([*link, *objs, *tail, '-o', control], check=True, cwd=self.out, env=self.env)
        control_sha = digest(control)
        if name == HOST:
            require(control_sha == HOST_CONTROL, 'unexpected host control link')
            require(shape(control) == shape(self.build / filename) == HOST_SHAPE, 'host shape changed')
        else:
            require(control_sha == ORIGINAL[filename], 'renderer did not relink exactly')
        control.unlink()
        path = self.out / filename
        objs[objs.index(old)] = new
        sp.run([*link, *objs, *tail, '-o', path], check=True, cwd=self.out, env=self.env)
        api = symbols(self.build / filename, '-D', '--defined-only')
        require(api == symbols(path, '-D', '--defined-only'), 'exported ABI changed')
        dynamic = sp.check_output(['readelf', '-dW', path], text=True)
        original = sp.check_output(['readelf', '-dW', self.build / filename], text=True)
        def tags(text):
            return [s.strip() for s in text.splitlines() if any(k in s for k in
                    ('(NEEDED)', '(FLAGS', '(RPATH)', '(RUNPATH)'))]
        require(tags(dynamic) == tags(original), 'link dependencies changed')
        return {'original': ORIGINAL[filename], 'control': control_sha,
                'objects': count, 'exports': len(api), 'source': digest(self.src / name),
                'object': digest(old), 'compiled': digest(new),
                'patched': digest(self.out / Path(name).name), 'diagnostic': digest(path)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('source', type=Path)
    p.add_argument('build', type=Path)
    p.add_argument('output', type=Path)
    args = p.parse_args()
    require(int(os.getenv('THOR_JOBS', '0')) >= 1, 'run through host_slots.py')
    os.umask(0o077)
    b = Builder(args.source, args.build, args.output)
    artifacts = {LINKS[k][0]: b.link(k) for k in (VK, HOST)}
    record = {'version': VERSION, 'state': STATE, 'artifacts': artifacts,
              'helpers': {n: digest(HERE / n) for n in
                          ('instrument.py', 'relink.py', 'jitter.h', 'capture.hpp')}}
    with (b.out / 'build.json').open('x') as out:
        json.dump(record, out, indent=2)
        out.write('\n')
    print('Verified both original objects, control links, exported ABI and dependencies.')


if __name__ == '__main__':
    main()
