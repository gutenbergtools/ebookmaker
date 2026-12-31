#!/usr/bin/env python
#  -*- mode: python; indent-tabs-mode: nil; -*- coding: UTF8 -*-

"""

Spider.py

Copyright 2009 by Marcello Perathoner
Copyright 2025 by Project Gutenberg

Distributable under the GNU General Public License Version 3 or newer.

Rudimentary Web Spider

"""
import copy
import fnmatch
import glob
import os.path
import urllib
import re

from six.moves import urllib

import libgutenberg.GutenbergGlobals as gg
from libgutenberg.GutenbergGlobals import NS
from libgutenberg.Logger import critical, debug, error, info, warning
from libgutenberg import MediaTypes

from ebookmaker import parsers
from ebookmaker.CommonCode import Options
from ebookmaker.ParserFactory import ParserFactory


OPS_AUDIO_MEDIATYPES = set((
    'audio/mpeg',
    'audio/ogg; codecs=opus',
    'audio/ogg',  # need both because spider believes type attribute
))

options = Options()

RE_PGLINK = re.compile(r'^https?://(www\.|)(gutenberg|pglaf)\.org(/|$)', re.I)
RE_DPLINK = re.compile(r'^https?://(www\.|)pgdp\.net(/|$)', re.I)

class Spider:
    """ A very rudimentary web spider. """

    def __init__(self, job):
        self.parsed_urls = set()
        self.parsers = []
        self.redirection_map = {}
        dirpath = os.path.dirname(job.url)  # url of the book directory

        # use for parser only
        self.include_urls = []
        self.include_urls += options.include_urls or [(dirpath)]
        self.include_mediatypes = []
        self.include_mediatypes += options.include_mediatypes
        if job.subtype == '.images' or job.type == 'rst.gen':
            self.include_mediatypes.append('image/*')
        if job.type in ('epub.images', 'epub.noimages',
                        'epub3.images', 'epub3.noimages'):
            self.include_mediatypes.extend([str(mt) for mt in OPS_AUDIO_MEDIATYPES])
        if job.type == 'html.images':
            self.include_mediatypes.append('*/*')

        self.exclude_urls = []
        self.exclude_urls += options.exclude_urls

        self.exclude_mediatypes = []
        self.exclude_mediatypes += options.exclude_mediatypes
        if job.type in {'epub.images', 'epub.noimages', 'epub3.images'}:
            self.exclude_mediatypes.append('application/xml')
            self.include_unknown = False
        else:
            self.include_unknown = True
        self.max_depth = options.max_depth or six.MAXSIZE
        self.jobtype = job.type
        self.job_dc = job.dc


    def recursive_parse(self, root_attribs):
        """ Do a recursive parse starting from url.

        Do a breadth-first traversal. Assuming the first page contains
        a linked TOC, this will get us a more natural ordering of the
        pages than a depth-first traversal.

        """

        queue = []

        debug("Start of retrieval")

        counter = 0
        self.enqueue(queue, 0, root_attribs, True)

        while queue:
            depth, attribs = queue.pop(0)
            orig_url = attribs.url
            url = self.redirect(attribs.url)
            orig_url = url
            if url in self.parsed_urls:
                continue
            parser = ParserFactory.create(url, attribs)
            if parser is None:
                continue
            if parser.attribs.url != orig_url:
                if not self.is_included_url(attribs):
                    continue
                
            # Maybe the url was redirected to something we already have?
            url = parser.attribs.url
            if url in self.parsed_urls:
                critical('no content in %s', url)
                continue
            self.parsed_urls.add(url)
            if hasattr(parser, 'add_title'):
                parser.add_title(self.job_dc)

            self.add_redirection(parser.attribs.orig_url, url)
            parser.pre_parse()
            self.parsers.append(parser)
            
            # the following code alters the the dom tree, so make a copy of the tree
            if hasattr(parser, 'xhtml') and parser.xhtml is not None:
                parser._xhtml = copy.deepcopy(parser.xhtml)

            # look for more documents to add to the queue
            # debug("Requesting iterlinks for: %s ..." % url)
            for url, elem in parser.iterlinks():
                counter += 1
                # webify_url() only touches local files: remote links pass through unchanged
                # instead of being run through os.path.realpath(). Symlinked files are
                # rejected instead of being resolved and linked to their target.
                if parsers.is_symlink(url):
                    error(f'{url} is a symlink')
                    continue
                resolved_url = parsers.webify_url(url)
                if resolved_url is None: # a local file that does not exist
                    critical('Missing file: %s' % url)
                    continue
                original_url = url
                url = resolved_url

                if url == parser.attribs.url or url in self.parsed_urls:
                    continue
                if elem.get('rel') == 'nofollow' and self.jobtype in (
                        'epub.images', 'epub3.images'):
                    # remove link to content not followed
                    elem.tag = 'span'
                    elem.set('data-nofollow-href', elem.get('href'))
                    del elem.attrib['href']
                    del elem.attrib['rel']
                    warning('not followed: %s' % url)
                    continue

                new_attribs = parsers.ParserAttributes()
                new_attribs.url = url
                new_attribs.referrer = parser.attribs.url

                # keep included links working when the canonical url changed (e.g. %-encoding)
                if self.is_included_url(new_attribs):
                    self.add_redirection(original_url, url)

                for k, v in elem.items():
                    if k in ('id', 'title'):
                        setattr(new_attribs, k, v)
                    elif k == 'type':
                        new_attribs.orig_mediatype = v
                    elif k == 'rel':
                        new_attribs.rel.update(v.lower().split())

                if not new_attribs.id:
                    # synthesize and set an id for backlink
                    seed = url + ' ' + str(counter)
                    new_attribs.id = f'id-{abs(hash(seed))}'
                    elem.attrib['id'] = new_attribs.id
   
                tag = elem.tag
                
                # this assignments sets mediatype on attribs
                is_image = self.is_image(new_attribs)

                if tag == NS.xhtml.a: 
                    if is_image and self.is_included_mediatype(new_attribs) and \
                            self.jobtype in ('epub.images', 'epub3.images'):
                        # need to wrap an image; special handling for epubs
                        wrapper_parser = parsers.WrapperParser.Parser(new_attribs)
                        if wrapper_parser.attribs.url not in self.parsed_urls:
                            ParserFactory.parsers[wrapper_parser.attribs.url] = wrapper_parser
                            self.parsers.append(wrapper_parser)
                            self.parsed_urls.add(wrapper_parser.attribs.url)
                        
                        elem.set('href', wrapper_parser.attribs.url)
                        new_attribs.referrer = wrapper_parser.attribs.url
                        elem.set('title', wrapper_parser.attribs.title)
                        self.enqueue(queue, depth + 1, new_attribs, False)
                    else:
                        # let enqueue decide what to do
                        self.enqueue(queue, depth + 1, new_attribs, True)
                        
                elif tag in (NS.xhtml.img, NS.xhtml.style, NS.xhtml.math):
                    if tag == NS.xhtml.style or is_image:
                        self.enqueue(queue, depth, new_attribs, False)
                    else:
                        error(f"{url} is not a supported image type")
                elif tag == NS.xhtml.link:
                    if new_attribs.rel.intersection(('stylesheet', 'icon')):
                        self.enqueue(queue, depth, new_attribs, False)
                    else:
                        self.enqueue(queue, depth + 1, new_attribs, True)
                elif tag in (NS.xhtml.object, NS.xhtml.source):
                    self.enqueue(queue, depth, new_attribs, False)

        debug("End of retrieval")

        # rewrite redirected urls
        if self.redirection_map:
            for parser in self.parsers:
                parser.remap_links(self.redirection_map)
        # remove parsers with missing content
        self.parsers = [parser for parser in self.parsers if parser.fp != None]

        self.topological_sort()


    def enqueue(self, queue, depth, attribs, is_doc):
        """ Enqueue url for parsing."""
        if attribs.id == 'start':
            queue.append((depth, attribs))
            return      

        if is_doc:
            if not self.is_included_url(attribs):
                #either way, we don't append to queue
                if attribs.url and (RE_PGLINK.search(attribs.url) or RE_DPLINK.search(attribs.url)):
                    info('PG link in %s: %s', attribs.referrer, attribs.url)
                else: 
                    warning('External link in %s: %s', attribs.referrer, attribs.url)
                return
            if depth >= self.max_depth:
                critical('Omitted file %s due to depth > max_depth' % attribs.url)
                return
            queue.append((depth, attribs))
            return

        # good media

        if self.is_included_url(attribs):
            if self.is_included_mediatype(attribs) or self.is_included_relation(attribs):
                queue.append((depth, attribs))
                return
        # bad media


    def is_image(self, attribs):
        """ Return True if png, gif, svg or jpg. """
        return self.get_mediatype(attribs) in parsers.ImageParser.mediatypes


    def is_included_url(self, attribs):
        """ Return True if this document is eligible. """

        url = parsers.webify_url(attribs.url)
        if not url:
            return False

        # Compare filesystem paths, never urls with paths: include_urls holds the book directory
        # (the dirname of job.url) as a plain path or as a url, and os.path.commonpath() raised
        # when it was given one of each. is_relative_to() also handles different drives and
        # letter case on Windows.
        path = parsers.url2path(url)
        included = any(self._matches_url_pattern(path, x) for x in self.include_urls)
        excluded = any(self._matches_url_pattern(path, x) for x in self.exclude_urls)
        if included and not excluded:
            return True

        debug("Dropping excluded %s" % url)
        return False


    @staticmethod
    def _matches_url_pattern(path, pattern):
        """ Match a path against a directory or a glob pattern. """
        pattern = parsers.url2path(pattern)
        if glob.has_magic(str(pattern)):
            return (fnmatch.fnmatchcase(str(path), str(pattern))
                    or fnmatch.fnmatchcase(path.as_uri(), str(pattern)))
        return path.is_relative_to(pattern)


    def get_mediatype(self, attribs):
        """ Get mediatype out of attribs, guessing if needed. """
        if attribs.orig_mediatype is None:
            mediatype = MediaTypes.guess_type(attribs.url)
            if mediatype:               
                attribs.orig_mediatype = mediatype
            else:
                return None
        return attribs.orig_mediatype


    def is_included_mediatype(self, attribs):
        """ Return True if this document is eligible. """

        mediatype = self.get_mediatype(attribs)
        if not mediatype:
            warning('Mediatype could not be determined from url %s' % attribs.url)
            return self.include_unknown # don't include in epubs if mediatype unknown

        included = any([fnmatch.fnmatch(mediatype, pattern)
                        for pattern in self.include_mediatypes])
        excluded = any([fnmatch.fnmatch(mediatype, pattern)
                        for pattern in self.exclude_mediatypes])

        if included and not excluded:
            return True

        if excluded:
            debug("Dropping excluded mediatype %s" % mediatype)

        return False


    def is_included_relation(self, attribs):
        """ Return True if this document is eligible. """

        keep = attribs.rel.intersection(('icon', 'important', 'linked_image'))
        if keep:
            debug("Not dropping after all because of rel.")

        return keep


    def topological_sort(self):
        """ Do a topological sort of documents using <link rel='next'> """

        relnext = [(p.attribs.referrer, p.attribs.url)
                   for p in self.parsers if 'next' in p.attribs.rel]
        if relnext:
            try:
                d = {}
                for order, url in enumerate(gg.topological_sort(relnext)):
                    d[url] = order
                    debug("%s order %d" % (url, order))
                for parser in self.parsers:
                    parser.order = d.get(parser.attribs.url, 999999)
                self.parsers.sort(key=lambda p: p.order)

            except Exception:
                pass


    def add_redirection(self, from_url, to_url):
        """ Remember this redirection. """

        if from_url != to_url:
            self.redirection_map[from_url] = to_url
            debug("Adding redirection from %s to %s" % (from_url, to_url))


    def redirect(self, url):
        """
        Redirect url.

        Parsers are cached under the 200 url. This is an offline redirect
        to find the 200 url.

        """
        return self.redirection_map.get(url, url)


    def dict_urls_mediatypes(self):
        """ Return a dict of all parsed urls and mediatypes. """
        return dict([(p.attribs.url, p.mediatype()) for p in self.parsers])


    def aux_file_iter(self):
        """ Iterate over image files. Return absolute urls. """

        for p in self.parsers:
            if hasattr(p, 'resize_image'):
                yield p.attribs.url
