"""Verify explicit worker configuration and delivery, independently of lock counts."""
import re

from clips import require


def usage(path, enabled, frames, *, temporal=True):
    log = path.read_text().splitlines() if path.exists() else []
    lines = [s for s in log if s.startswith('post_motion')]
    if not enabled:
        require(not lines, f'unexpected enhanced mode on {path}')
        return None
    if not temporal and not lines:
        # Early workers only logged a requested temporal arm. Newer
        # workers always acknowledge the build setting, even if inactive.
        return None
    require(len(lines) == 2 and lines[0] == 'post_motion=1', f'unconfirmed enhanced mode on {path}')
    count = re.fullmatch(r'post_motion_sources=(0|[1-9][0-9]*)', lines[1])
    require(count and int(count[1]) <= frames, f'invalid source count on {path}')
    if not temporal:
        require(int(count[1]) == 0, f'enhancement leaked into a spatial arm on {path}')
        return None
    return int(count[1])
