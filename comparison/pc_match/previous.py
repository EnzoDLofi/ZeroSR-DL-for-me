"""Locate an exact earlier capture, either raw or in the compact evidence index."""
import json
import re

from build import digest
from clips import require


def options(previous, name):
    if previous.is_file():
        return ['--previous', previous, '--previous-case', name]
    return ['--previous', previous / name / 'report.json']


def read(previous, name):
    source = json.loads(previous.read_text())
    if name is None:
        require(source.get('complete'), 'unfinished replay baseline')
        return source, digest(previous)
    require(name in source.get('captures', {}), 'case missing from replay index')
    record = source['captures'][name]
    sha = record['report_sha256']
    require(re.fullmatch('[0-9a-f]{64}', sha) and record['zero'] in source.get('builds', {}) and
            {'zero-accum', 'zero-center', 'zero-current'} <= set(record['results']),
            'incomplete replay index')
    return record, sha
