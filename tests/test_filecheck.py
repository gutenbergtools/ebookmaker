#!/usr/bin/env python
# -*- coding: utf-8 -*-
import io
import os
import unittest
import zipfile

from ebookmaker.CommonCode import EbookmakerBadFileException, options
from ebookmaker.FileCheck import check_bytes, check_file

FILES = os.path.join(os.path.dirname(__file__), 'files')
JPEG = os.path.join(FILES, '43172/43172-h/images/image.jpg')
MPEG = os.path.join(FILES, '43172/43172-h/music/test.mp3')


class TestFileCheck(unittest.TestCase):

    def setUp(self):
        options.validate = True

    def tearDown(self):
        options.validate = False

    def test_existing_files_are_accepted(self):
        for rel in (
            '43172/43172-h/43172-h.html',
            '43172/43172-h/images/image.jpg',
            '43172/43172-h/music/test.mp3',
            '69030/69030-0.txt',
            '33968/33968-rst/33968-rst.rst',
        ):
            check_file(os.path.join(FILES, rel))

    def test_html_variants_are_accepted(self):
        check_bytes(b'<!DOCTYPE html><html><body><p>Hello</p></body></html>', 'book.html')
        check_bytes(b'<?xml version="1.0"?><html><body><p>XML</p></body></html>', 'book.html')
        check_bytes('<html><body><p>caf\xe9</p></body></html>'.encode('latin-1'), 'book.html')
        check_bytes(b'body { color: black; }', 'style.css')

    def test_equivalent_extensions_are_accepted(self):
        with open(JPEG, 'rb') as fp:
            check_bytes(fp.read(), 'cover.jfif')
        check_bytes(b'MThd\x00\x00\x00\x06\x00\x00\x00\x01\x00\x60', 'tune.midi')
        check_bytes(b'<?xml version="1.0"?><score-partwise/>', 'score.musicxml')

    def test_compressed_musicxml_with_mimetype_is_accepted(self):
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, 'w') as mxl:
            mxl.writestr('mimetype', 'application/vnd.recordare.musicxml',
                         compress_type=zipfile.ZIP_STORED)
            mxl.writestr('META-INF/container.xml',
                         '<?xml version="1.0"?><container><rootfiles>'
                         '<rootfile full-path="score.xml"/></rootfiles></container>',
                         compress_type=zipfile.ZIP_DEFLATED)
            mxl.writestr('score.xml',
                         '<?xml version="1.0"?><score-partwise version="4.0"/>',
                         compress_type=zipfile.ZIP_DEFLATED)
        check_bytes(archive.getvalue(), 'score.mxl')

    def test_jpeg_named_png_is_rejected(self):
        with open(JPEG, 'rb') as fp:
            data = fp.read()
        with self.assertRaises(EbookmakerBadFileException):
            check_bytes(data, 'cover.png')

    def test_mp3_named_mp3_is_accepted(self):
        with open(MPEG, 'rb') as fp:
            data = fp.read()
            check_bytes(data, 'test.mp3')

    def test_utf16_is_rejected(self):
        with self.assertRaises(EbookmakerBadFileException):
            check_bytes('UTF-16 text.\n'.encode('utf-16'), 'book.txt')

    def test_text_that_quotes_php_code_is_accepted(self):
        check_bytes(b'A PHP script starts with <?php and ends with ?>.\n', 'manual.txt')
        check_bytes(b'<html><body><pre><?php echo 1; ?></pre></body></html>', 'manual.html')
