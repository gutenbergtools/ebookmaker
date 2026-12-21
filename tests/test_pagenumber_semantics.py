"""Verify author-supplied page-break semantics through the EPUB CLI."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from lxml import etree, html
from PIL import Image


SOURCE = '''<!doctype html>
<html lang="zh"><head><meta charset="utf-8"><title>印刷頁碼測試</title>
<style>.pagenum, .pageno, .versenum { position: absolute; right: 0; }</style></head>
<body><h1 id="chapter">第一章</h1>
<p id="sentence">沿山徑往<span class="pagenum" id="page7" role="doc-pagebreak" aria-label="第七頁">7</span>前走。</p>
<p>沒有名稱<span class="pagenum" id="page8" role="doc-pagebreak">8</span>。</p>
<p>作者名稱<span class="pageno" id="pagexii" role="doc-pagebreak" title="序言第十二頁">xii</span>。</p>
<p>異體頁碼<span class="pagenum" id="pagehan" role="doc-pagebreak" aria-label="原書第四頁">四</span>。</p>
<p>空標籤<span class="pagenum" id="blank" role="doc-pagebreak" aria-label="" title="Back of plate four">iv</span>。</p>
<p>空參照<span class="pagenum" id="empty-ref" role="doc-pagebreak" aria-labelledby=" " title="第五張插頁背面">v</span>。</p>
<p>空標題<span class="pagenum" id="blank-title" role="doc-pagebreak" title="" aria-label="">21</span>。</p>
<p>空白標題<span class="pagenum" id="space-title" role="doc-pagebreak" title="  ">22</span>。</p>
<p>外部參照<span class="pagenum" id="outside" role="doc-pagebreak" aria-labelledby="printed-label">vi</span>。</p>
<p id="printed-label">原書第六頁</p>
<p>內部參照<span class="pagenum" id="inside" role="doc-pagebreak" aria-labelledby="inside-label"><span id="inside-label">本卷<b>第十二頁</b></span></span>。</p>
<p>未標示角色<span class="pagenum" id="legacy9">9</span>。</p>
<p>不定位<span class="ordinary" id="plain10" role="doc-pagebreak" aria-label="普通第十頁">10</span>。</p>
<p>詩行<span class="versenum" id="verse11">11</span>。</p>
<p><a id="jump" href="#page7">跳至第七頁</a></p>
</body></html>'''


def with_id(doc, marker):
    node, = doc.xpath('//*[@id=$marker]', marker=marker)
    return node


class TestPrintedPagebreaks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        directory = Path(work.name)
        input_file = directory / 'chapter.html'
        input_file.write_text(SOURCE, encoding='utf-8')
        cover = directory / 'cover.png'
        Image.new('RGB', (600, 900), '#eeddbb').save(cover)
        output = directory / 'output'
        output.mkdir()
        repository = Path(__file__).resolve().parents[1]
        env = {**os.environ, 'PYTHONPATH': str(repository / 'src')}
        subprocess.run(
            [sys.executable, str(repository / 'scripts' / 'ebookmaker'),
             '--make=test', '--cover=' + cover.as_uri(),
             '--output-dir=' + str(output), str(input_file)],
            env=env, check=True, capture_output=True,
        )
        cls.epub3, cls.nav = cls.get_epub(output, '*-images-epub3.epub')
        cls.epub2, _ = cls.get_epub(output, '*-images-epub.epub')
        books = list(output.glob('*.html')) + list(output.glob('*.htm'))
        cls.html, = [html.fromstring(p.read_bytes()) for p in books if b'id="page7"' in p.read_bytes()]

    @staticmethod
    def get_epub(directory, glob):
        archive, = directory.glob(glob)
        with ZipFile(archive) as book:
            filename, = [name for name in book.namelist()
                         if name.endswith(('.xhtml', '.html')) and b'id="page7"' in book.read(name)]
            nav = etree.fromstring(book.read('OEBPS/toc.xhtml')) if 'OEBPS/toc.xhtml' in book.namelist() else None
            return etree.fromstring(book.read(filename)), nav

    def test_epub3_keeps_author_semantics_without_inline_page_numbers(self):
        attributes = {
            'page7': ('7', '第七頁', None),
            'page8': ('8', None, None),
            'pagexii': ('序言第十二頁', None, None),
            'pagehan': ('四', '原書第四頁', None),
            'blank': ('Back of plate four', '', None),
            'empty-ref': ('第五張插頁背面', None, ' '),
            'blank-title': ('21', '', None),
            'space-title': ('22', None, None),
        }
        for marker, (title, label, labelledby) in attributes.items():
            with self.subTest(marker=marker):
                node = with_id(self.epub3, marker)
                self.assertEqual('doc-pagebreak', node.get('role'))
                self.assertEqual(label, node.get('aria-label'))
                self.assertEqual(labelledby, node.get('aria-labelledby'))
                self.assertEqual(title, node.get('title'))
                self.assertEqual('x-ebookmaker-pageno', node.get('class'))
                self.assertFalse(''.join(node.itertext()))
        self.assertEqual('沿山徑往前走。', ''.join(with_id(self.epub3, 'sentence').itertext()))
        self.assertEqual('原書第六頁', ''.join(with_id(self.epub3, 'printed-label').itertext()))
        self.assertTrue(with_id(self.epub3, 'jump').get('href').endswith('#page7'))
        links = self.nav.xpath('//*[@id="pages"]//*[local-name()="a"]')
        self.assertEqual(
            [('page7', '7'), ('page8', '8'), ('pagexii', 'xii'), ('pagehan', '四'),
             ('blank', 'iv'), ('empty-ref', 'v'), ('blank-title', '21'),
             ('space-title', '22'), ('outside', 'vi'),
             ('inside', '本卷第十二頁'), ('legacy9', '9')],
            [(link.get('href').rsplit('#', 1)[1], ''.join(link.itertext())) for link in links],
        )

    def test_epub2_html_and_unmarked_controls(self):
        for marker, number in [('page7', '7'), ('page8', '8'), ('pagexii', 'xii'), ('pagehan', '四')]:
            with self.subTest(marker=marker):
                node = with_id(self.epub2, marker)
                self.assertIsNone(node.get('role'))
                self.assertIsNone(node.get('aria-label'))
                self.assertIsNone(node.get('aria-labelledby'))
                self.assertEqual(number, node.get('title'))
                self.assertFalse(''.join(node.itertext()))
                self.assertEqual(number, ''.join(with_id(self.html, marker).itertext()))
        node = with_id(self.epub3, 'plain10')
        self.assertEqual('doc-pagebreak', node.get('role'))
        self.assertEqual('普通第十頁', node.get('aria-label'))
        self.assertEqual('10', ''.join(node.itertext()))
        for marker in ('legacy9', 'verse11', 'outside', 'inside'):
            node = with_id(self.epub3, marker)
            self.assertIsNone(node.get('role'))
            self.assertIsNone(node.get('aria-labelledby'))
            self.assertFalse(''.join(node.itertext()))
