#!/usr/bin/env python
# -*- coding: utf-8 -*-
import os
import tempfile
import unittest
from types import SimpleNamespace

from ebookmaker import EbookMaker, WriterFactory
from ebookmaker.CommonCode import Job, Options

_MISSING = object()


class FakeWriter:
    def build(self, job):
        with open(os.path.join(job.outputdir, job.outputfile), 'w') as fp:
            fp.write('ok')

    def validate(self, job):
        return 0


class TestMetadataWriter(unittest.TestCase):

    def test_writer_without_url(self):
        options = Options()
        saved = {
            name: getattr(options, name, _MISSING)
            for name in ('rewrite', 'input_mediatype', 'validate',
                         'packager', 'outputdir')
        }
        had_writer = 'rdf' in WriterFactory.writers
        old_writer = WriterFactory.writers.get('rdf')
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                options.rewrite = []
                options.input_mediatype = None
                options.validate = False
                options.packager = None
                options.outputdir = tmpdir
                WriterFactory.writers['rdf'] = SimpleNamespace(Writer=FakeWriter)
                job = Job('rdf')
                job.ebook = 1
                job.outputdir = tmpdir
                job.outputfile = 'test.rdf'
                job.dc = SimpleNamespace()
                EbookMaker.do_job(job)
                self.assertTrue(os.path.exists(
                    os.path.join(tmpdir, 'test.rdf')))
        finally:
            for name, value in saved.items():
                if value is _MISSING:
                    if hasattr(options, name):
                        delattr(options, name)
                else:
                    setattr(options, name, value)
            if had_writer:
                WriterFactory.writers['rdf'] = old_writer
            else:
                WriterFactory.writers.pop('rdf', None)
