#!/usr/bin/env python
# -*- coding: utf-8 -*-
'''
run this with
python -m unittest -v tests.test_css
'''

import unittest

# importing HTMLWriter sets cssutils.ser.prefs.validOnly = True, as in production
from ebookmaker.writers import HTMLWriter
from ebookmaker.parsers.CSSParser import Parser


def serialize(css):
    parser = Parser()
    parser.parse_string(css)
    return parser.sheet.cssText.decode('utf-8')


class TestCssUnits(unittest.TestCase):

    def test_css3_length_units_are_kept(self):
        for value in ['4ch', '2rem', '30vw', '50vh', '10vmin', '10vmax', '1.5ch', '0']:
            with self.subTest(value=value):
                out = serialize('p.close { padding-right: %s; }' % value)
                self.assertIn('padding-right: %s' % value, out)

    def test_ch_in_shorthand_is_kept(self):
        out = serialize('p { margin: 0 2ch 0 1em; }')
        self.assertIn('margin: 0 2ch 0 1em', out)

    def test_css21_length_units_are_kept(self):
        for value in ['4em', '2ex', '10px', '1in', '1cm', '10mm', '12pt', '1pc']:
            with self.subTest(value=value):
                out = serialize('p { padding-right: %s; }' % value)
                self.assertIn('padding-right: %s' % value, out)

    def test_invalid_unit_is_dropped(self):
        # the other tests only mean something if invalid CSS gets dropped
        out = serialize('p { padding-right: 4foo; text-align: right; }')
        self.assertNotIn('4foo', out)
        self.assertIn('text-align: right', out)
