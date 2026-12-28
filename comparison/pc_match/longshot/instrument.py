"""Local-only host and Vulkan diagnostic patches. No launcher or guest changes."""
import hashlib
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOST = 'host/rx_backend.c'
VK = 'gpu/vk/vk_temporal.cpp'
SOURCES = {
    HOST: 'ef9c37a690faa81eaeaea72b04ab783229b55ef718aa663611ef424d2b38454d',
    VK: '701c196151679b9bb5c77430667332db830f4a0306346e2860ec5cfc7bcd3bfc',
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def replace(text, pattern, repl):
    result, n = re.subn(pattern, repl, text, flags=re.MULTILINE)
    require(n == 1, f'expected one match for {pattern}')
    return result


def host(text):
    text = replace(text, r'^#include "hos\.h"$', r'\g<0>' + '\n#include "jitter.h"')
    return replace(text, r'^( +)return (dlss_jitter_clip\([^\n;]+\));$',
                   r'\1return zero_after_projection(\2, (unsigned)frame, sample.width, sample.height, out);')


def renderer(text):
    text = replace(text, r'^#include "vk_work\.h"[^\n]*$', r'\g<0>' + '\n#include "capture.hpp"')
    text = replace(text, r'^ +ic\.usage = [^\n]+;$', r'\g<0>' +
                   '\n    if (zero_capture::requested()) ic.usage |= VK_IMAGE_USAGE_TRANSFER_SRC_BIT;')
    return replace(text, r'^    if \(!engine\.e->evaluate\(cmd, f\)\) \{$', """
    auto *zero_take = zero_capture::before(cmd, f, now,
        !strcmp(engine.e->short_name, "DLSS") && !hdr && !pre && !show_motion, motion, actors);
    const bool zero_evaluated = engine.e->evaluate(cmd, f);
    if (zero_take) {
        if (zero_evaluated) zero_capture::after(cmd, *zero_take);
        later([zero_take] { zero_capture::retire(*zero_take); });
    }
    if (!zero_evaluated) {""")


def emit(root, name, output):
    require(name in SOURCES and digest(root / name) == SOURCES[name], 'unrecognized host source')
    text = (root / name).read_text()
    path = output / Path(name).name
    with path.open('x') as f:
        f.write((host if name == HOST else renderer)(text))
    return path
