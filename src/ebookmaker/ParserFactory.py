#!/usr/bin/env python
#  -*- mode: python; indent-tabs-mode: nil; -*- coding: UTF8 -*-

"""

ParserFactory.py

Copyright 2009-14 by Marcello Perathoner
Copyright 2025 by Project Gutenberg

Distributable under the GNU General Public License Version 3 or newer.

"""


import importlib
import re
import os.path

import six
from six.moves import urllib

import requests

from libgutenberg import MediaTypes
from libgutenberg.Logger import critical, debug, error, info
import libgutenberg.GutenbergGlobals as gg

from ebookmaker import parsers
from ebookmaker.CommonCode import Options
from ebookmaker.FileCheck import check_bytes, check_file, EbookmakerBadFileException
from ebookmaker.Version import VERSION

options = Options()
parser_modules = {}

def load_parsers():
    """ See what types we can parse. """

    for fn in importlib.resources.files('ebookmaker.parsers').iterdir():
        modulename, ext = os.path.splitext(fn.name)
        if ext == '.py':
            if modulename.endswith('Parser'):
                module = importlib.import_module('ebookmaker.parsers.' + modulename)
                debug("Loading parser from module: %s for mediatypes: %s" % (
                    modulename, ', '.join(module.mediatypes)))
                for mediatype in module.mediatypes:
                    parser_modules[mediatype] = module

    return parser_modules.keys()


def unload_parsers():
    """ Unload parser modules. """
    for k in parser_modules.keys():
        del parser_modules[k]


class ParserFactory:
    """ A factory and a cache for parsers.

    So we don't reparse the same file twice.

    """

    parsers = {} # cache: parsers[url] = parser
    sources = {} # sources[outfile] = source

    @staticmethod
    def get(attribs):
        """ Get the right kind of parser. """

        try:
            mediatype = attribs.orig_mediatype
            if mediatype == 'text/plain' and attribs.referrer:
                # don't use GutenbergTextParser, it's a linked text file
                return parsers.TxtParser(attribs)
            return parser_modules[mediatype].Parser(attribs)
        except (AttributeError, KeyError):
            return parser_modules['*/*'].Parser(attribs)


    @classmethod
    def create(cls, url, attribs=None):
        """ Create an appropriate parser. """

        url = parsers.webify_url(url)
        if url is None:
            return None
        if attribs is None:
            attribs = parsers.ParserAttributes()

        debug("Need parser for %s" % url)

        # first check if input url is in output directory (we've already made it!)
        if gg.is_same_path(os.path.abspath(options.outputdir), os.path.dirname(url)):
            # find the file (and the parser) used to make the file
            if url in cls.sources:
                if cls.sources[url] in cls.parsers:
                    parser = cls.parsers[cls.sources[url]]
                    parser.reset()
                    parser.attribs.update(attribs)
                    return parser



        if url in cls.parsers:
            debug("... reusing parser for %s" % url)
            # reuse same parser, maybe already filled with data
            parser = cls.parsers[url]
            parser.reset()
            parser.attribs.update(attribs)
            # debug(str(parser.attribs))
            return parser

        scheme = urllib.parse.urlsplit(url).scheme
        if scheme == 'resource':
            fp = cls.open_resource(url, attribs)
        elif scheme in ('http', 'https'):
            fp = cls.open_url(url, attribs)
        else:
            try:
                fp = cls.open_file(url, attribs)
            except EbookmakerBadFileException as ebf:
                critical(f'Bad file: {url}')
                return None
        if fp is None:
            return None
        if attribs.url in cls.parsers:
            # reuse parser because parsing may be expensive, eg. reST docs
            # debug("... reusing parser for %s" % attribs.url)
            parser = cls.parsers[attribs.url]
            parser.attribs.update(attribs)
            return parser

        # ok. so we have to create a new parser
        debug(f"... creating new parser for {url}")

        if hasattr(options, 'mediatype_from_extension') and options.mediatype_from_extension:
            attribs.orig_mediatype = MediaTypes.guess_type(url)

        attribs.orig_url = url
        parser = cls.get(attribs)
        parser.fp = fp

        cls.parsers[url] = parser

        return parser


    @classmethod
    def open_url(cls, url, attribs):
        """ Open url for parsing. """

        fp = requests.get(
            url,
            stream=True,
            headers={
                'User-Agent': "EbookMaker/%s (+http://pypi.python.org/ebookmaker)" % VERSION
            },
            proxies=options.config.PROXIES
        )
        attribs.orig_mediatype = fp.headers.get('Content-Type', 'application/octet-stream')
        debug("... got mediatype %s from server" % str(attribs.orig_mediatype))
        attribs.orig_url = url
        attribs.url = fp.url
        check_bytes(fp.content, fp.url or url)
        return six.BytesIO(fp.content)


    @classmethod
    def open_file(cls, url, attribs):
        """ Open a local file for parsing. """
        def open_file_from_path(path):
            try:
                return open(url, 'rb')
            except FileNotFoundError:
                critical('Missing file: %s' % url)
            except IsADirectoryError:
                critical('Missing file is a directory: %s' % url)
            return None

        if re.search(r'^([a-zA-z]:|/)', url):
            fp = open_file_from_path(url)
        else:
            try:
                # handles all the flavors of file: urls, including on windows
                fp = urllib.request.urlopen(url)
                url = fp.url
            except urllib.error.URLError as what:
                fp = None
                critical('Missing file: %s' % what.reason)
                return None
            except ValueError:  # just a relative path?
                fp = open_file_from_path(url)
            

        attribs.orig_mediatype = MediaTypes.guess_type(url)

        debug("... got mediatype %s from guess_type" % str(attribs.orig_mediatype))
        attribs.orig_url = attribs.url = url
        if fp is not None:
            check_file(url)
        return fp


    @classmethod
    def open_resource(cls, orig_url, attribs):
        """ Open a python package resource file for parsing. """

        # resource://python.package/filename.ext

        o = urllib.parse.urlsplit(orig_url)
        package = o.hostname
        filename = o.path[1:]
        ref = importlib.resources.files(package).joinpath(filename)
        fp = ref.open('rb')
        attribs.orig_mediatype = MediaTypes.guess_type(filename)

        debug("... got mediatype %s from guess_type" % str(attribs.orig_mediatype))
        attribs.orig_url = orig_url
        attribs.url = orig_url
        contents = fp.read()
        fp.seek(0)
        check_bytes(contents, filename)
        return fp


    @classmethod
    def clear_parser_cache(cls):
        """ Clear parser cache to free memory. """

        # debug: kill refs
        for dummy_url, parser in cls.parsers.items():
            del parser

        cls.parsers = {}
