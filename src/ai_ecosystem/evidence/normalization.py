"""Deterministic serialization, hashing and text normalization."""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def tokens(text):
    return re.findall(r'\w+', unicodedata.normalize('NFKC', str(text or '')).casefold())


def normalized_body(text):
    # Keep paragraphs and case for later attribution/context reconstruction.
    return '\n'.join(' '.join(line.split()) for line in unicodedata.normalize('NFKC', text).splitlines()).strip()


def has_phrase(text_tokens, phrase):
    needle = tokens(phrase)
    return bool(needle) and (' ' + ' '.join(needle) + ' ') in (' ' + ' '.join(text_tokens) + ' ')


def host(url):
    try:
        return (urlsplit(url if '://' in (url or '') else 'https://' + (url or '')).hostname or '').lower().removeprefix('www.').rstrip('.')
    except ValueError:
        return ''
