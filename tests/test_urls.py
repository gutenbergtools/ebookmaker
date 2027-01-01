#!/usr/bin/env python
# -*- coding: utf-8 -*-
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from ebookmaker import parsers
from ebookmaker.Spider import Spider


class TestUrls(unittest.TestCase):

    def test_plain_path_percent_decoding(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            image = Path(tmpdir) / 'two words.jpg'
            image.write_bytes(b'image')
            old_cwd = os.getcwd()
            os.chdir(tmpdir)
            try:
                self.assertEqual(
                    parsers.webify_url('two%20words.jpg'), str(image.resolve()))
            finally:
                os.chdir(old_cwd)
            self.assertEqual(
                parsers.webify_url(str(Path(tmpdir) / 'two%20words.jpg')),
                str(image.resolve()))

    def test_include_exclude_globs_and_directories(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            book = Path(tmpdir).resolve()
            images = book / 'images'
            extra = book / 'extra'
            images.mkdir()
            extra.mkdir()
            image = images / 'two words.jpg'
            extra_image = extra / 'b.jpg'
            image.write_bytes(b'image')
            extra_image.write_bytes(b'image')

            spider = Spider.__new__(Spider)
            spider.include_urls = [str(book)]
            spider.exclude_urls = ['*/extra/*']
            self.assertTrue(spider.is_included_url(
                SimpleNamespace(url=str(image))))
            self.assertFalse(spider.is_included_url(
                SimpleNamespace(url=str(extra_image))))

            spider.exclude_urls = [
                str(extra_image.as_uri()).replace('b.jpg', '*')]
            self.assertFalse(spider.is_included_url(
                SimpleNamespace(url=str(extra_image))))

            spider.exclude_urls = [str(extra)]
            self.assertFalse(spider.is_included_url(
                SimpleNamespace(url=str(extra_image))))

            spider.include_urls = [str(images / '*')]
            spider.exclude_urls = []
            self.assertTrue(spider.is_included_url(
                SimpleNamespace(url=str(image))))
            self.assertFalse(spider.is_included_url(
                SimpleNamespace(url=str(extra_image))))
