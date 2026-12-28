#!/usr/bin/env python
# -*- coding: utf-8 -*-
import os
import unittest
from ebookmaker.EbookMaker import config
from ebookmaker.CommonCode import ebook_alt_text, Options
options = Options()

class TestFromTxt(unittest.TestCase):
    def setUp(self):
        config()

    def test_fetch(self):
        # test having a local alt file
        # make sure there's a file $PRIVATE/logs/alt/alt67098.json with a sample map with 10 entries
        eat = ebook_alt_text.get_map(67098)
        self.assertTrue(len(eat) > 10)
        # test a book with no images
        eat = ebook_alt_text.get_map(57448)
        self.assertTrue(len(eat)==2)
        # test a book with images and alt text
        eat = ebook_alt_text.get_map(20782)
        self.assertTrue(len(eat['img_images_eest_C3th.jpg']) > 50)
        eat = ebook_alt_text.get_map('xx')
        self.assertFalse(eat)
