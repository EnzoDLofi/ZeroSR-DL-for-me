#!/usr/bin/env python3
"""Build offline randomized synchronized A/B motion pairs with verified RGB."""
from argparse import ArgumentParser
from contextlib import ExitStack
import hashlib
import itertools
import json
from pathlib import Path
import random
import secrets
import struct
import subprocess
import tempfile

import numpy as np

from build import HERE, digest
from clips import require
from streams import checked


def check_sequence(folder, width, height, fps, frames, expected):
    """Verify the encoded pixels again when accepting a completed review."""
    names = [folder / f'{i:05d}.png' for i in range(frames)]
    require(not folder.is_symlink() and sorted(folder.glob('*.png')) == names,
            'frame count mismatch')
    start = b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR' + struct.pack('>IIBB', width, height, 8, 2)
    for path in names:
        require(path.is_file() and not path.is_symlink(), 'invalid picture')
        with path.open('rb') as image:
            require(image.read(len(start)) == start, 'wrong PNG dimensions or format')
    command = ['ffmpeg', '-v', 'error', '-nostdin', '-threads', '1', '-filter_threads', '1',
               '-framerate', str(fps), '-i', folder / '%05d.png', '-pix_fmt', 'rgb24', '-threads', '1',
               '-f', 'hash', '-hash', 'sha256', '-']
    decoded = subprocess.check_output(command, text=True).strip()
    require(decoded == 'SHA256=' + expected, 'RGB decode changed a pixel')


def encode(src, folder, width, height, fps, frames):
    """Lossless full-size PNG sequence. Verify decoded RGB, ignoring output alpha."""
    folder.mkdir()
    ff = ['ffmpeg', '-v', 'error', '-nostdin', '-threads', '1', '-filter_threads', '1']
    pattern = folder / '%05d.png'
    subprocess.run([*ff, '-f', 'rawvideo', '-pixel_format', 'rgba', '-video_size', f'{width}x{height}',
                    '-framerate', str(fps), '-i', src, '-pix_fmt', 'rgb24', '-threads', '1',
                    '-compression_level', '2', '-start_number', '0', pattern], check=True)
    rgb = hashlib.sha256()
    for frame in np.memmap(src, 'u1', mode='r', shape=(frames, height, width, 4)):
        rgb.update(frame[..., :3].tobytes())
    check_sequence(folder, width, height, fps, frames, rgb.hexdigest())
    return rgb.hexdigest()


def capture(path):
    report = path / 'report.json'
    data = json.loads(report.read_text())
    require(data['complete'], 'unfinished capture')
    return data, digest(report)


def build(source, out, seed, candidate=None):
    data, source_sha = capture(source)
    setup = data['settings']
    if candidate is None:
        tracks = [(arm, source, data, source_sha, arm)
                  for arm in ('zero-accum', 'dlss-rgss', 'fsr4-rgss')]
    else:
        paired, candidate_sha = capture(candidate)
        require(paired.get('previous_report_sha256') == source_sha, 'unpaired candidate report')
        for field in ('settings', 'textures', 'reference'):
            require(paired[field] == data[field], 'different candidate ' + field)
        require(paired['sources']['rgss'] == data['sources']['rgss'], 'different candidate inputs')
        tracks = [('baseline', source, data, source_sha, 'zero-accum'),
                  ('candidate', candidate, paired, candidate_sha, 'zero-accum')]
    paths = [(name, folder / (arm + '.rgba'), sha, report['results'][arm])
             for name, folder, report, sha, arm in tracks]
    build_tracks(out, seed, setup, paths)


def build_tracks(out, seed, setup, tracks, *, key=None):
    """Package verified RGBA streams with a separate answer key."""
    w, h = setup['display']
    fps, frames = setup['fps'], setup['frames']
    key = key or out.with_name(out.name + '-key.json')
    require(not key.exists() and not key.resolve().is_relative_to(out.resolve()),
            'existing answer key or key inside review')
    require(2 <= len(tracks) <= 4 and len({t[0] for t in tracks}) == len(tracks), 'invalid blind tracks')
    rng = random.Random(seed)
    tracks = list(tracks)
    rng.shuffle(tracks)
    answer = {'seed': seed, 'settings': setup, 'tracks': {}, 'viewing': 'full-loops-v1'}
    with tempfile.TemporaryDirectory(dir=out.parent) as temporary, ExitStack() as handles:
        images = []
        for i, (name, file, sha, result) in enumerate(tracks):
            track = f'track-{i+1}'
            image = handles.enter_context(checked(file, Path(temporary) / track,
                                                   result['sha256'], result.get('packed_sha256')))
            require(image.stat().st_size == frames * w * h * 4, 'stream size mismatch')
            images.append((track, name, sha, image))
        out.mkdir(mode=0o700)
        for track, name, sha, image in images:
            rgb = encode(image, out / track, w, h, fps, frames)
            answer['tracks'][track] = {'arm': name, 'report_sha256': sha, 'rgb_sha256': rgb}
    # Reverse combination order to preserve the original three-track seed map.
    pairs = [list(p) for p in itertools.combinations(answer['tracks'], 2)][::-1]
    for pair in pairs:
        rng.shuffle(pair)
    rng.shuffle(pairs)
    answer['order'] = pairs
    answer['pairs'] = [[answer['tracks'][track]['arm'] for track in pair] for pair in pairs]
    # A neutral id binds a downloaded ballot to its own key even when several
    # presentations shuffle into the same track order.
    answer['id'] = hashlib.sha256(json.dumps(answer, sort_keys=True).encode()).hexdigest()[:24]
    meta = {'id': answer['id'], 'width': w, 'height': h, 'fps': fps, 'frames': frames, 'pairs': pairs}
    template = (HERE / 'review.html').read_text()
    (out / 'index.html').write_text(template.replace('/*SCENE*/null', json.dumps(meta)))
    key.touch(mode=0o600, exist_ok=False)
    key.write_text(json.dumps(answer, indent=2) + '\n')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--candidate', type=Path, help='compare the two Zero temporal arms only')
    parser.add_argument('--seed', type=int, default=secrets.randbits(63))
    args = parser.parse_args()
    build(args.capture, args.output, args.seed, args.candidate)
