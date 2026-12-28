"""Optional lossless stream retention, verified before discarding scratch."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import subprocess

from build import digest
from clips import require


def pack(source, dest, sha):
    with dest.open('xb') as output:
        subprocess.run(['zstd', '-q', '-3', '--single-thread', '-c', source], stdout=output, check=True)
    with subprocess.Popen(['zstd', '-q', '-d', '-c', dest], stdout=subprocess.PIPE) as process:
        observed = hashlib.file_digest(process.stdout, 'sha256').hexdigest()
        require(process.wait() == 0 and observed == sha, 'packed stream round-trip failed')
    return digest(dest)


@contextmanager
def checked(source, link, sha, packed_sha=None):
    """Expose a verified stream under a temporary link for a same-user local reader."""
    if source.is_file():
        require(digest(source) == sha, 'changed stream ' + source.name)
        link.symlink_to(source.resolve())
        yield link
        return
    archive = source.with_name(source.name + '.zst')
    if packed_sha:
        require(digest(archive) == packed_sha, 'changed packed stream ' + source.name)
    with os.fdopen(os.memfd_create('pc-' + source.name), 'wb') as stream:
        link.symlink_to(Path('/proc') / str(os.getpid()) / 'fd' / str(stream.fileno()))
        subprocess.run(['zstd', '-q', '-d', '-c', archive], stdout=stream, check=True)
        require(digest(link) == sha, 'changed stream ' + source.name)
        yield link
