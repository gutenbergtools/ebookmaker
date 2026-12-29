"""Check title and subtitle groups in EPUB 2 and EPUB 3."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from lxml import etree


ROOT = Path(__file__).resolve().parents[1]
SOURCE = """<!doctype html>
<html lang="en"><head><title>Field Notes</title><meta charset="utf-8">
<link rel="coverpage" href="cover.jpg">
<style>
body > hgroup.title[title="An hgroup example"] { text-align: center; }
@media handheld { hgroup > p { font-style: italic; } }
hgroup-caption { font-style: italic; }
</style>
</head><body>
<hgroup class="title" id="intro" title="An hgroup example">
<h1>Field Notes</h1><p>Learning outdoors</p>
</hgroup>
<p>Read the <a href="#intro">title</a> again.</p>
</body></html>"""


class TestHeadingGroup(unittest.TestCase):
    def test_hgroup(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'book.html'
            source.write_text(SOURCE, encoding='utf-8')
            shutil.copy(ROOT / 'src/ebookmaker/writers/cover.jpg', tmp)
            out = Path(tmp) / 'out'
            out.mkdir()
            subprocess.run([
                sys.executable, str(ROOT / 'scripts/ebookmaker'), '--make=test',
                '--ebook=10001', '--title=Field Notes', '--author=A. Reader',
                f'--output-dir={out}', str(source),
            ], check=True)

            for suffix in ('epub', 'images-epub', 'images-epub3'):
                with self.subTest(suffix=suffix), ZipFile(out / f'10001-{suffix}.epub') as book:
                    roots = [etree.fromstring(book.read(name)) for name in book.namelist()
                             if name.endswith(('.html', '.xhtml'))]
                    css = '\n'.join(book.read(name).decode() for name in book.namelist()
                                    if name.endswith('.css'))
                    group, = [e for root in roots for e in root.iter() if e.get('id') == 'intro']
                    epub3 = suffix == 'images-epub3'
                    self.assertEqual(etree.QName(group).localname, 'hgroup' if epub3 else 'div')
                    self.assertEqual(etree.QName(group.getparent()).localname, 'body')
                    self.assertIn('title', group.get('class').split())
                    self.assertEqual(group.get('title'), 'An hgroup example')
                    if not epub3:
                        self.assertIn('hgroup', group.get('class').split())
                    self.assertEqual([(etree.QName(e).localname, e.text) for e in group],
                                     [('h1', 'Field Notes'), ('p', 'Learning outdoors')])
                    selector = 'hgroup' if epub3 else 'div.hgroup'
                    self.assertIn(f'body > {selector}.title[title="An hgroup example"]', css)
                    self.assertIn(f'{selector} > p', css)
                    self.assertIn('hgroup-caption', css)
                    self.assertNotIn('div.hgroup-caption', css)
