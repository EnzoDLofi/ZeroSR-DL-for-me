"""Bind selected private files to a compact public index. No tools or SDKs are executed."""
import argparse
import hashlib
import json
from pathlib import Path

from build import digest


def contents(path):
    if path.is_symlink():
        raise ValueError('symlink in retained files')
    if path.is_file():
        yield path
    elif path.is_dir():
        for child in sorted(path.iterdir()):
            yield from contents(child)
    else:
        raise ValueError('missing or special retained file')


def group_paths(root, names):
    found = set()
    for name in sorted(names):
        path = Path(name)
        if path.is_absolute() or '..' in path.parts or str(path) != name or not path.parts:
            raise ValueError('expected normalized relative path')
        if any(p.is_symlink() for p in [root / path, *(root / part for part in path.parents)]):
            raise ValueError('symlink in retained path')
        if path in found or found.intersection(path.parents):
            raise ValueError('overlapping selections')
        found.add(path)
        yield name, root / path


def scan(root, names):
    root = root.resolve(strict=True)
    lines = []
    records = {}
    for name, folder in group_paths(root, names):
        count = size = 0
        group = hashlib.sha256()
        for file in contents(folder):
            relative = str(file.relative_to(root))
            if not relative.isprintable() or '\\' in relative:
                raise ValueError('unrepresentable sha256sum name')
            before = file.stat()
            row = f'{digest(file)}  {relative}\n'.encode()
            after = file.stat()
            if (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino):
                raise ValueError('file changed during scan')
            count += 1
            size += before.st_size
            group.update(row)
            lines.append(row)
        if not count:
            raise ValueError('empty retained group ' + name)
        records[name] = {'bytes': size, 'files': count, 'sha256': group.hexdigest()}
    if not records:
        raise ValueError('no retention groups')
    manifest = b''.join(lines)
    index = {
        'schema': 1, 'manifest_sha256': hashlib.sha256(manifest).hexdigest(), 'files': len(lines),
        'bytes': sum(g['bytes'] for g in records.values()), 'groups': records,
    }
    return manifest, index


def seal(root, private, anchor, names):
    for path in (private, anchor):
        if path.exists() or path.is_symlink():
            raise ValueError('refusing to overwrite a manifest')
        if any(path.resolve().is_relative_to(selected.resolve()) for _, selected in group_paths(root, names)):
            raise ValueError('manifest inside selected files')
    if private.resolve() == anchor.resolve():
        raise ValueError('use separate public and private paths')
    checksum, record = scan(root, names)
    private.touch(mode=0o600, exist_ok=False)
    private.write_bytes(checksum)
    with anchor.open('x') as stream:
        json.dump(record, stream, indent=2, sort_keys=True)
        stream.write('\n')
    return record


def verify(root, private, anchor):
    expected = json.loads(anchor.read_text())
    if private.is_symlink() or digest(private) != expected['manifest_sha256']:
        raise ValueError('private manifest differs from recorded digest')
    checksum, record = scan(root, expected['groups'])
    for name, values in record['groups'].items():
        if values != expected['groups'][name]:
            raise ValueError('changed retained group ' + name)
    if record != expected or checksum != private.read_bytes():
        raise ValueError('manifest mismatch')
    return record


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    make = commands.add_parser('seal', help='new manifest and compact anchor')
    for task in (make, commands.add_parser('verify', help='check anchor, manifest and all selected files')):
        task.add_argument('root', type=Path)
        task.add_argument('private', type=Path, help='local SHA256SUMS file')
        task.add_argument('anchor', type=Path, help='compact JSON index')
    make.add_argument('groups', nargs='+', help='relative files or directories below the private root')
    args = parser.parse_args()
    if args.action == 'seal':
        result = seal(args.root, args.private, args.anchor, args.groups)
    else:
        result = verify(args.root, args.private, args.anchor)
    print(f"{len(result['groups'])} groups, {result['files']} files, {result['bytes']} bytes")
    print('Private manifest SHA-256', result['manifest_sha256'])
