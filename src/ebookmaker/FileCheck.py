#!/usr/bin/env python
#  -*- mode: python; indent-tabs-mode: nil; -*- coding: UTF8 -*-

"""

FileCheck.py

Copyright 2026 by Project Gutenberg

Distributable under the GNU General Public License Version 3 or newer.

Validate book files from their contents using Magika.

"""

import os
from functools import lru_cache

from six.moves import urllib

from ebookmaker.CommonCode import EbookmakerBadFileException, options

# PG .txt is not always labeled txt. Magika omits some equivalent extensions
# that ebookmaker already accepts, and may call a compressed MusicXML file a jar.
TEXT_EXTENSIONS = {'txt', 'htm', 'html', 'xhtml', 'rst', 'css', 'svg', 'xml', 'md'}
ALIASES = {
    'jfif': {'jpg', 'jpeg'}, 'midi': {'mid'}, 'oga': {'ogg'},
    'mobile': {'html', 'htm', 'xhtml', 'xht'}, 'musicxml': {'xml'},
}


@lru_cache(None)
def _detector():
    from magika import Magika
    return Magika()


@lru_cache(None)
def _check_file(path, name, mtime_ns, size):
    with open(path, 'rb') as fp:
        check_bytes(fp.read(), name)


def check_file(name):
    """ Reject a local file whose contents do not match its name. """
    if not getattr(options, 'validate', False):
        return
    parts = urllib.parse.urlsplit(name)
    path = urllib.request.url2pathname(parts.path) if parts.scheme == 'file' else name
    if parts.scheme not in ('', 'file') or not os.path.isfile(path):
        return
    stat = os.stat(path)
    _check_file(path, name, stat.st_mtime_ns, stat.st_size)


def check_bytes(data, name):
    """ Reject in-memory contents that do not match the file name. """
    if not getattr(options, 'validate', False) or not data:
        return
    result = _detector().identify_bytes(data)
    if not result.ok:
        raise EbookmakerBadFileException('Unable to identify file contents: %s' % name)
    ext = os.path.splitext(urllib.parse.urlsplit(name).path)[1][1:].lower()
    label = str(result.output.label)
    allowed = {e.lower() for e in result.output.extensions}
    if allowed & ALIASES.get(ext, set()):
        allowed.add(ext)
    text_ok = result.output.is_text and ext in TEXT_EXTENSIONS
    mxl_ok = ext == 'mxl' and label in {'zip', 'jar'}
    if ext and allowed and ext not in allowed and not text_ok and not mxl_ok:
        raise EbookmakerBadFileException(
            'File contents (%s) do not match the extension: %s' % (label, name))
    if result.output.is_text and b'\x00' in data:
        raise EbookmakerBadFileException(
            'File contents do not match the extension: %s' % name)
