"""Exercise local inline background-image references through the EPUB CLI."""

import os
import posixpath
import subprocess
import sys
import tempfile
import unittest
from html import escape
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from PIL import Image


REPO = Path(__file__).resolve().parents[1]
DECLARATIONS = "color: #432f51; background-image: url('images/bg.png') !important; height: 100%"
CONTROL = "font-style: italic; padding: 0 1em"
SHEET = ".example { background-image: url(images/bg.png); }"


BACKGROUND_URLS = {
    'compact': "url('images/bg.png')",
    'spaced': "url( 'images/bg.png' )",
    'multiline': 'url(\n  "images/bg.png"\n)',
    'bare': 'url( images/bg.png )',
    'parentheses-spaced': "url( 'images/chapter (1).png' )",
    'parentheses-multiline': 'url(\n  "images/chapter (2).png"\n)',
    'parentheses-compact': "url('images/chapter (3).png')",
    'parentheses-encoded': "url( 'images/chapter%20%284%29.png' )",
}
BACKGROUND_FILES = {
    'parentheses-spaced': 'chapter (1).png',
    'parentheses-multiline': 'chapter (2).png',
    'parentheses-compact': 'chapter (3).png',
    'parentheses-encoded': 'chapter (4).png',
}


def declarations(tag, syntax='compact'):
    style = DECLARATIONS.replace(BACKGROUND_URLS['compact'], BACKGROUND_URLS[syntax])
    if tag == 'hr':
        return style + '; background-size: contain'
    return style


def packaged_declarations(tag, syntax, relative):
    if syntax in ('compact', 'parentheses-compact'):
        return declarations(tag, syntax).replace('images/' + BACKGROUND_FILES.get(syntax, 'bg.png'),
                                                 relative)
    quoted = f'"{relative}"' if syntax in ('parentheses-spaced', 'parentheses-multiline') else relative
    return declarations(tag).replace(BACKGROUND_URLS['compact'], f'url({quoted})')


def make_book(directory, inline, stylesheet, tag, syntax='compact'):
    (directory / 'images').mkdir()
    background = BACKGROUND_FILES.get(syntax, 'bg.png')
    Image.new('RGB', (12, 16), '#316399').save(directory / 'images' / background)
    Image.new('RGB', (220, 220), '#802846').save(directory / 'cover.png')
    sheet = SHEET if syntax not in BACKGROUND_FILES else SHEET.replace('images/bg.png', f'"images/{background}"')
    head_css = f'<style>{sheet}</style>' if stylesheet else ''
    attr = f' style="{escape(declarations(tag, syntax), quote=True)}"' if inline else ''
    if tag == 'hr':
        example = f'<hr class="example" id="example"{attr}>'
    else:
        link = ' href="#target"' if tag == 'a' else ''
        example = f'<{tag} class="example" id="example"{attr}{link}>Sample</{tag}>'
    (directory / 'book.html').write_text(
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        f'<title>Background image test</title>{head_css}</head><body>'
        f'<h1>Test</h1>{example}'
        f'<p id="target" style="{CONTROL}">Control</p></body></html>',
        encoding='utf-8',
    )


def convert(directory):
    cmd = [
        sys.executable, str(REPO / 'scripts/ebookmaker'),
        '--make=test', '--output-file=bg-test',
        '--cover=' + (directory / 'cover.png').as_uri(),
        '--output-dir=' + str(directory / 'out'), str(directory / 'book.html'),
    ]
    return subprocess.run(
        cmd, cwd=directory, check=True, capture_output=True, text=True,
        env=dict(os.environ, PYTHONPATH=str(REPO / 'src'), PYTHONHASHSEED='0'),
    )


def background_members(archive):
    return [
        name for name in archive.namelist()
        if name.endswith('.png')
        and posixpath.basename(name).split('_')[-1] != 'cover.png'
    ]


def find_element(archive, id_):
    for name in archive.namelist():
        if not name.endswith(('.xhtml', '.html')):
            continue
        root = ElementTree.fromstring(archive.read(name))
        node = root.find(f".//*[@id='{id_}']")
        if node is not None:
            return name, node
    raise AssertionError(f'Element {id_!r} is missing')


class TestEpubInlineBackground(unittest.TestCase):

    def test_local_background_images_are_packaged(self):
        for inline, stylesheet, tag, syntax in (
            (True, False, 'div', 'compact'), (False, True, 'div', 'compact'),
            (True, True, 'div', 'compact'), (True, False, 'a', 'compact'),
            (True, False, 'hr', 'compact'), (True, False, 'div', 'spaced'),
            (True, False, 'div', 'multiline'), (True, False, 'div', 'bare'),
            (True, False, 'div', 'parentheses-spaced'),
            (True, False, 'div', 'parentheses-multiline'),
            (True, False, 'div', 'parentheses-compact'),
            (True, False, 'div', 'parentheses-encoded'),
            (True, True, 'div', 'parentheses-spaced'),
        ):
            with self.subTest(inline=inline, stylesheet=stylesheet, tag=tag, syntax=syntax):
                with tempfile.TemporaryDirectory() as tmp:
                    directory = Path(tmp)
                    make_book(directory, inline, stylesheet, tag, syntax)
                    result = convert(directory)
                    out = directory / 'out'
                    image_book = out / 'bg-test-images-epub3.epub'
                    self.assertTrue(image_book.is_file(), result.stderr)
                    with ZipFile(image_book) as book:
                        paths = background_members(book)
                        self.assertEqual(len(paths), 1)
                        content, element = find_element(book, 'example')
                        self.assertEqual(find_element(book, 'target')[1].get('style'), CONTROL)
                        if inline:
                            relative = posixpath.relpath(paths[0], posixpath.dirname(content))
                            self.assertEqual(element.get('style'),
                                             packaged_declarations(tag, syntax, relative))
                        if tag == 'a':
                            self.assertTrue(element.get('href', '').endswith('#target'))
                        if stylesheet:
                            filename = posixpath.basename(paths[0])
                            self.assertTrue(any(
                                f'url({filename})' in book.read(name).decode('utf-8')
                                for name in book.namelist() if name.endswith('.css')
                            ))
                        manifest = ElementTree.fromstring(book.read('OEBPS/content.opf'))
                        items = manifest.findall('.//{http://www.idpf.org/2007/opf}item')
                        self.assertEqual(
                            [item.get('media-type') for item in items
                             if posixpath.join('OEBPS', item.get('href', '')) == paths[0]],
                            ['image/png'],
                        )
                    with ZipFile(out / 'bg-test-epub.epub') as book:
                        self.assertEqual(background_members(book), [])
