#!/usr/bin/env python
# -*- coding: utf-8 -*-
'''
Unit tests for HTML5 table repair in ebookmaker (issue #368).
'''
import copy
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from collections import defaultdict

from lxml import etree

from ebookmaker.EbookMaker import config
from ebookmaker.CommonCode import Options
from ebookmaker.parsers.HTMLParser import Parser
from ebookmaker.parsers import ParserAttributes
from ebookmaker.writers.HTMLWriter import Writer, serialize
from ebookmaker.parsers import table_repair as tr

options = Options()

CELL_TAGS = frozenset({'td', 'th'})
ROWGROUP_TAGS = frozenset({'thead', 'tbody', 'tfoot'})
PADDING_STYLE_PARTS = ('border: none', 'background: transparent')


def _parse_int(value, default=1):
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _normalize_style(style):
    if not style:
        return ''
    parts = []
    for chunk in style.split(';'):
        chunk = ' '.join(chunk.strip().split())
        if chunk:
            parts.append(chunk.lower())
    return ';'.join(parts)


def _is_padding_cell(cell):
    if cell.tag not in CELL_TAGS:
        return False
    if (cell.text or '').strip():
        return False
    if len(cell):
        return False
    style = _normalize_style(cell.get('style'))
    return all(part.lower() in style for part in PADDING_STYLE_PARTS)


def _table_row_entries(table):
    """Return (row_group, row_index_in_group, global_index, tr) for each data row."""
    entries = []
    global_idx = 0
    for child in table:
        if child.tag in ROWGROUP_TAGS:
            for ri, tr in enumerate(child.findall('tr')):
                entries.append((child, ri, global_idx, tr))
                global_idx += 1
    return entries


def _rowspan_extent(cell, row_group, row_index_in_group):
    raw = cell.get('rowspan')
    if raw is not None:
        try:
            value = int(raw)
        except (TypeError, ValueError):
            value = 1
        if value == 0:
            rows_in_group = len(row_group.findall('tr'))
            return max(1, rows_in_group - row_index_in_group)
        if value < 1:
            return 1
        return value
    return 1


def form_grid(table):
    """
    Approximate the formed table grid: per-row width, cell start positions,
    and rowspan occupancy used for structural assertions.
    """
    starts = set()
    row_widths = []
    starts_per_row = defaultdict(int)
    global_idx = 0

    for child in table:
        if child.tag not in ROWGROUP_TAGS:
            continue
        rows = child.findall('tr')
        occupied = {}
        row_occupied = [set() for _ in rows]
        for ri, tr in enumerate(rows):
            col = 0
            for cell in tr:
                if cell.tag not in CELL_TAGS:
                    continue
                while (ri, col) in occupied:
                    col += 1
                colspan = _parse_int(cell.get('colspan'), 1)
                if colspan < 1:
                    colspan = 1
                rowspan = _rowspan_extent(cell, child, ri)
                last_row_in_group = len(rows) - 1
                max_rowspan = last_row_in_group - ri + 1
                if cell.get('rowspan') != '0':
                    rowspan = min(rowspan, max_rowspan)

                starts.add((global_idx, col))
                starts_per_row[global_idx] += 1
                for dr in range(rowspan):
                    for dc in range(colspan):
                        occupied[(ri + dr, col + dc)] = cell
                        row_occupied[ri + dr].add(col + dc)
                col += colspan

            occupied_cols = row_occupied[ri]
            row_widths.append((max(occupied_cols) + 1) if occupied_cols else 0)
            global_idx += 1

    if not row_widths:
        return 0, [], set(), {}, []
    max_cols = max(row_widths)
    column_starts = {c for _, c in starts}
    return max_cols, row_widths, starts, starts_per_row, column_starts


def count_column_markup(table):
    """Effective <col> count from colgroup/col markup."""
    total = 0
    for col in table.xpath('./colgroup/col | ./col'):
        total += max(1, _parse_int(col.get('span'), 1))
    for colgroup in table.xpath('./colgroup[not(col)]'):
        total += max(1, _parse_int(colgroup.get('span'), 1))
    return total


def table_cell_snapshot(table):
    """Serializable picture of table cells for unchanged-table comparisons."""
    snapshot = []
    for _, _, _, tr in _table_row_entries(table):
        row = []
        for cell in tr:
            if cell.tag not in CELL_TAGS:
                continue
            row.append({
                'tag': cell.tag,
                'text': (cell.text or '').strip(),
                'colspan': cell.get('colspan'),
                'rowspan': cell.get('rowspan'),
                'class': cell.get('class'),
                'style': cell.get('style'),
            })
        snapshot.append(row)
    return snapshot


def wrap_body(fragment):
    return (
        '<!DOCTYPE html>\n'
        '<html><head><title>table test</title></head>\n'
        f'<body>{fragment}</body></html>'
    )


def run_html_pipeline(html, table_index=0):
    """HTMLParser.pre_parse() then HTMLWriter.xhtml_to_html(), like production HTML output."""
    attribs = ParserAttributes()
    attribs.url = 'file:///test/files/12345/12345-h/12345-h.htm'
    attribs.orig_url = attribs.url
    parser = Parser(attribs)
    parser.buffer = html.encode('utf-8')
    parser.pre_parse()
    doc = copy.deepcopy(parser.xhtml)
    Writer.xhtml_to_html(doc)
    for elem in doc.getiterator():
        if elem.tag is not etree.Comment:
            elem.tag = etree.QName(elem).localname
    etree.cleanup_namespaces(doc)
    tables = doc.xpath('//table')
    if not tables:
        raise AssertionError('no table found in pipeline output')
    return doc, tables[table_index]


def run_table_pipeline(body_fragment, table_index=0):
    return run_html_pipeline(wrap_body(body_fragment), table_index=table_index)


def assert_table_structure(self, table):
    """Grid invariants expected after table repair."""
    max_cols, row_widths, _, starts_per_row, column_starts = form_grid(table)
    if not row_widths:
        return
    self.assertTrue(
        len(set(row_widths)) == 1,
        f'ragged row widths {row_widths}, expected uniform {max_cols}',
    )
    self.assertEqual(
        row_widths[0],
        max_cols,
        'first row width should match table width',
    )
    for col in range(max_cols):
        self.assertIn(
            col,
            column_starts,
            f'column {col} has no cell beginning in it',
        )
    for gri in range(len(row_widths)):
        self.assertGreater(
            starts_per_row.get(gri, 0),
            0,
            f'row {gri} has no cells starting on it',
        )
    direct_cells = table.xpath(
        './thead/tr/td | ./thead/tr/th | ./tbody/tr/td | ./tbody/tr/th | '
        './tfoot/tr/td | ./tfoot/tr/th'
    )
    for cell in direct_cells:
        if cell.get('colspan') is not None:
            self.assertGreater(
                _parse_int(cell.get('colspan'), 1),
                0,
                'colspan must not be zero on output',
            )
        if cell.get('rowspan') is not None and cell.get('rowspan') != '0':
            self.assertGreater(
                _parse_int(cell.get('rowspan'), 1),
                0,
                'rowspan must not be zero except rowspan="0"',
            )
    for col in table.xpath('./colgroup/col | ./col'):
        span = col.get('span')
        if span is not None:
            self.assertGreater(_parse_int(span, 1), 0, 'col span must not be zero')
    for colgroup in table.xpath('./colgroup'):
        span = colgroup.get('span')
        if span is not None and colgroup.xpath('./col'):
            self.fail('colgroup should not keep span when it has col children')
        if span is not None and not colgroup.xpath('./col'):
            self.assertGreater(_parse_int(span, 1), 0, 'colgroup span must not be zero')

    col_markup = count_column_markup(table)
    if col_markup:
        self.assertEqual(
            col_markup,
            max_cols,
            'column markup width should match grid width',
        )

    entries = _table_row_entries(table)
    for row_group, ri, gri, tr in entries:
        for cell in tr.xpath('./td | ./th'):
            rs = _rowspan_extent(cell, row_group, ri)
            if cell.get('rowspan') == '0':
                continue
            rows_in_group = len(row_group.findall('tr'))
            self.assertLessEqual(
                ri + rs,
                rows_in_group,
                f'rowspan overflows row group for {etree.tostring(cell)}',
            )


def find_html_validator():
    """Return a validator argv prefix, or None when no Nu checker is configured."""
    if hasattr(options.config, 'HTML_VALIDATOR') and options.config.HTML_VALIDATOR:
        return options.config.HTML_VALIDATOR.split()
    for name in ('vnu', 'vnu.jar'):
        path = shutil.which(name)
        if path:
            return ['java', '-jar', path] if path.endswith('.jar') else [path]
    for envname in ('HTML_VALIDATOR', 'VNU_JAR'):
        val = os.environ.get(envname, '').strip()
        if val:
            if val.endswith('.jar'):
                return ['java', '-jar', val]
            return val.split()
    return None


TABLE_NU_PATTERN = re.compile(
    r'(table|colspan|rowspan|column count|column \d+|colgroup|cell)',
    re.I,
)


class TablePipelineTestCase(unittest.TestCase):
    """Shared harness for table repair expectations."""

    @classmethod
    def setUpClass(cls):
        config()
        import logging
        from libgutenberg import Logger
        Logger.set_log_level(logging.WARNING)

    def pipeline_table(self, fragment, index=0):
        _, table = run_table_pipeline(fragment, table_index=index)
        return table

    def assert_cells_unchanged(self, table, expected_snapshot):
        self.assertEqual(table_cell_snapshot(table), expected_snapshot)

    def assert_valid_repaired_table(self, table):
        assert_table_structure(self, table)

    def assert_table_passes_nu(self, doc):
        validator = find_html_validator()
        if not validator:
            self.skipTest('no HTML validator (HTML_VALIDATOR / vnu.jar) available')
        with tempfile.NamedTemporaryFile('wb', suffix='.html', delete=False) as fp:
            fp.write(serialize(doc))
            path = fp.name
        try:
            result = subprocess.run(
                validator + [path],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
            combined = (result.stdout + result.stderr).decode('utf-8', errors='replace')
            table_msgs = [
                line for line in combined.splitlines()
                if TABLE_NU_PATTERN.search(line)
            ]
            self.assertEqual(
                table_msgs,
                [],
                f'Nu table diagnostics:\\n' + '\\n'.join(table_msgs),
            )
        finally:
            os.unlink(path)


class TestValidTablesUnchanged(TablePipelineTestCase):
    """Already-valid tables must not be structurally altered by repair."""

    def test_simple_tbody(self):
        fragment = '''
        <table>
          <tbody>
            <tr><td>A</td><td>B</td></tr>
            <tr><td>C</td><td>D</td></tr>
          </tbody>
        </table>'''
        expected = [
            [{'tag': 'td', 'text': 'A', 'colspan': None, 'rowspan': None, 'class': None, 'style': None},
             {'tag': 'td', 'text': 'B', 'colspan': None, 'rowspan': None, 'class': None, 'style': None}],
            [{'tag': 'td', 'text': 'C', 'colspan': None, 'rowspan': None, 'class': None, 'style': None},
             {'tag': 'td', 'text': 'D', 'colspan': None, 'rowspan': None, 'class': None, 'style': None}],
        ]
        table = self.pipeline_table(fragment)
        self.assert_valid_repaired_table(table)
        self.assert_cells_unchanged(table, expected)
        self.assertFalse(any(_is_padding_cell(c) for c in table.xpath('.//td')))

    def test_explicit_span_one_attributes_preserved(self):
        fragment = '''
        <table>
          <colgroup span="1"></colgroup>
          <colgroup><col span="1"/></colgroup>
          <tbody>
            <tr><td colspan="1">A</td><td>B</td></tr>
          </tbody>
        </table>'''
        table = self.pipeline_table(fragment)
        self.assert_valid_repaired_table(table)
        bare_cg = table.xpath('./colgroup[not(col)]')[0]
        self.assertEqual(bare_cg.get('span'), '1')
        col = table.xpath('./colgroup[col]/col')[0]
        self.assertEqual(col.get('span'), '1')
        first_cell = table.xpath('./tbody/tr/td')[0]
        self.assertEqual(first_cell.get('colspan'), '1')

    def test_colgroup_and_cols(self):
        fragment = '''
        <table>
          <colgroup><col/><col span="2"/></colgroup>
          <tbody>
            <tr><td>1</td><td>2</td><td>3</td></tr>
          </tbody>
        </table>'''
        table = self.pipeline_table(fragment)
        self.assert_valid_repaired_table(table)
        self.assertEqual(count_column_markup(table), 3)
        self.assert_cells_unchanged(table, [[
            {'tag': 'td', 'text': '1', 'colspan': None, 'rowspan': None, 'class': None, 'style': None},
            {'tag': 'td', 'text': '2', 'colspan': None, 'rowspan': None, 'class': None, 'style': None},
            {'tag': 'td', 'text': '3', 'colspan': None, 'rowspan': None, 'class': None, 'style': None},
        ]])

    def test_thead_tbody_tfoot(self):
        fragment = '''
        <table>
          <thead><tr><th>H1</th><th>H2</th></tr></thead>
          <tbody><tr><td>a</td><td>b</td></tr></tbody>
          <tfoot><tr><td>f1</td><td>f2</td></tr></tfoot>
        </table>'''
        table = self.pipeline_table(fragment)
        self.assert_valid_repaired_table(table)
        foot = table.find('tfoot')
        body = table.find('tbody')
        self.assertIsNotNone(foot)
        self.assertIsNotNone(body)
        self.assertTrue(
            list(table).index(foot) > list(table).index(body),
            'tfoot should follow tbody after HTMLWriter',
        )

    def test_rowspan_and_colspan(self):
        fragment = '''
        <table>
          <tbody>
            <tr><td rowspan="2">R</td><td colspan="2">X</td></tr>
            <tr><td>A</td><td>B</td></tr>
          </tbody>
        </table>'''
        table = self.pipeline_table(fragment)
        self.assert_valid_repaired_table(table)
        self.assert_cells_unchanged(table, [
            [
                {'tag': 'td', 'text': 'R', 'colspan': None, 'rowspan': '2', 'class': None, 'style': None},
                {'tag': 'td', 'text': 'X', 'colspan': '2', 'rowspan': None, 'class': None, 'style': None},
            ],
            [
                {'tag': 'td', 'text': 'A', 'colspan': None, 'rowspan': None, 'class': None, 'style': None},
                {'tag': 'td', 'text': 'B', 'colspan': None, 'rowspan': None, 'class': None, 'style': None},
            ],
        ])

    def test_rowspan_zero(self):
        fragment = '''
        <table>
          <tbody>
            <tr><td rowspan="0">Head</td><td>v</td></tr>
            <tr><td>w</td></tr>
          </tbody>
        </table>'''
        table = self.pipeline_table(fragment)
        self.assert_valid_repaired_table(table)
        head = table.xpath('.//td[@rowspan="0"]')
        self.assertEqual(len(head), 1)
        self.assertEqual(head[0].text, 'Head')

    def test_nested_tables_independent(self):
        fragment = '''
        <table id="outer">
          <tbody>
            <tr>
              <td>before</td>
              <td><table id="inner"><tbody><tr><td>inner</td></tr></tbody></table></td>
            </tr>
          </tbody>
        </table>'''
        doc, outer = run_table_pipeline(fragment)
        inner = doc.xpath('//table[@id="inner"]')[0]
        self.assert_valid_repaired_table(outer)
        self.assert_valid_repaired_table(inner)
        self.assertEqual(len(outer.xpath('./tbody/tr')), 1)
        self.assertEqual(len(inner.xpath('./tbody/tr')), 1)
        outer_cells = outer.xpath('./tbody/tr[1]/td')
        self.assertEqual(len(outer_cells), 2)
        self.assertEqual((outer_cells[0].text or '').strip(), 'before')
        self.assertEqual(len(outer_cells[1].xpath('./table')), 1)

    def test_nested_broken_tables_repaired_independently(self):
        fragment = '''
        <table id="outer">
          <tbody>
            <tr><td>A</td><td>B</td><td>C</td></tr>
            <tr><td>short</td></tr>
            <tr>
              <td colspan="3">
                <table id="inner">
                  <tbody>
                    <tr><td>x</td><td>y</td></tr>
                    <tr><td>z</td></tr>
                  </tbody>
                </table>
              </td>
            </tr>
          </tbody>
        </table>'''
        doc, outer = run_table_pipeline(fragment)
        inner = doc.xpath('//table[@id="inner"]')[0]
        self.assert_valid_repaired_table(outer)
        self.assert_valid_repaired_table(inner)
        outer_rows = outer.xpath('./tbody/tr')
        self.assertEqual(len(outer_rows), 3)
        self.assertEqual(len(outer_rows[1].xpath('./td')), 3)
        self.assertTrue(_is_padding_cell(outer_rows[1].xpath('./td')[1]))
        self.assertTrue(_is_padding_cell(outer_rows[1].xpath('./td')[2]))
        inner_rows = inner.xpath('./tbody/tr')
        self.assertEqual(len(inner_rows), 2)
        self.assertEqual(len(inner_rows[1].xpath('./td')), 2)
        self.assertTrue(_is_padding_cell(inner_rows[1].xpath('./td')[1]))
        self.assertEqual((inner_rows[1].xpath('./td')[0].text or '').strip(), 'z')


class TestShortRowsPadded(TablePipelineTestCase):
    """Short rows gain trailing empty padding cells (PG #57555 style)."""

    def test_trailing_pad_with_col_markup(self):
        fragment = '''
        <table>
          <colgroup><col/><col/><col/></colgroup>
          <tbody>
            <tr><td>full</td><td>row</td><td>here</td></tr>
            <tr><td>short</td></tr>
          </tbody>
        </table>'''
        table = self.pipeline_table(fragment)
        self.assert_valid_repaired_table(table)
        last_row = table.xpath('./tbody/tr')[1]
        cells = last_row.xpath('./td')
        self.assertEqual(len(cells), 3)
        self.assertEqual(cells[0].text, 'short')
        for pad in cells[1:]:
            self.assertTrue(_is_padding_cell(pad))


class TestExpandColumnMarkup(TablePipelineTestCase):
    """Too few <col> elements vs real width (PG #18655)."""

    def test_add_cols_when_rows_are_wider(self):
        fragment = '''
        <table>
          <colgroup><col/><col/></colgroup>
          <tbody>
            <tr><td>a</td><td>b</td><td>c</td></tr>
            <tr><td>1</td><td>2</td><td>3</td></tr>
          </tbody>
        </table>'''
        table = self.pipeline_table(fragment)
        self.assert_valid_repaired_table(table)
        self.assertEqual(count_column_markup(table), 3)


class TestRaggedRowsWithoutCols(TablePipelineTestCase):
    """Ragged widths without column markup (PG #44231 style)."""

    def test_pad_narrow_first_row(self):
        fragment = '''
        <table>
          <tbody>
            <tr><td>A</td><td>B</td></tr>
            <tr><td>C</td><td>D</td><td>E</td><td>F</td></tr>
          </tbody>
        </table>'''
        table = self.pipeline_table(fragment)
        self.assert_valid_repaired_table(table)
        first = table.xpath('./tbody/tr')[0]
        self.assertEqual(len(first.xpath('./td')), 4)
        self.assertTrue(_is_padding_cell(first.xpath('./td')[2]))
        self.assertTrue(_is_padding_cell(first.xpath('./td')[3]))

    def test_pad_narrow_middle_row(self):
        fragment = '''
        <table>
          <tbody>
            <tr><td>w1</td><td>w2</td><td>w3</td></tr>
            <tr><td>only</td></tr>
            <tr><td>x</td><td>y</td><td>z</td></tr>
          </tbody>
        </table>'''
        table = self.pipeline_table(fragment)
        self.assert_valid_repaired_table(table)
        middle = table.xpath('./tbody/tr')[1]
        pads = [c for c in middle.xpath('./td') if _is_padding_cell(c)]
        self.assertEqual(len(middle.xpath('./td')), 3)
        self.assertEqual(len(pads), 2)


class TestPhantomColumnCollapse(TablePipelineTestCase):
    """Columns covered only by colspan collapse (PG #46823)."""

    def test_decrement_colspan_instead_of_splitting(self):
        fragment = '''
        <table>
          <tbody>
            <tr><td colspan="2">one</td><td>two</td></tr>
            <tr><td colspan="2">three</td><td>four</td></tr>
          </tbody>
        </table>'''
        table = self.pipeline_table(fragment)
        self.assert_valid_repaired_table(table)
        max_cols, _, _, _, _ = form_grid(table)
        self.assertEqual(max_cols, 2)
        for cell in table.xpath('.//td[@colspan]'):
            self.assertEqual(_parse_int(cell.get('colspan'), 1), 1)
        texts = [c.text for c in table.xpath('./tbody/tr/td')]
        self.assertEqual(texts, ['one', 'two', 'three', 'four'])

    def test_drop_phantom_col_with_colgroup(self):
        fragment = '''
        <table>
          <colgroup><col/><col/><col/></colgroup>
          <tbody>
            <tr><td colspan="2">one</td><td>two</td></tr>
            <tr><td colspan="2">three</td><td>four</td></tr>
          </tbody>
        </table>'''
        table = self.pipeline_table(fragment)
        self.assert_valid_repaired_table(table)
        max_cols, _, _, _, _ = form_grid(table)
        self.assertEqual(max_cols, 2)
        self.assertEqual(count_column_markup(table), 2)
        self.assertEqual(len(table.xpath('./colgroup/col')), 2)
        for cell in table.xpath('./tbody/tr/td'):
            if cell.get('colspan') is not None:
                self.assertEqual(_parse_int(cell.get('colspan'), 1), 1)
        texts = [c.text for c in table.xpath('./tbody/tr/td')]
        self.assertEqual(texts, ['one', 'two', 'three', 'four'])


class TestRowspanClamp(TablePipelineTestCase):
    """Rowspan must not extend past its row group."""

    def test_clamp_to_tbody_length(self):
        fragment = '''
        <table>
          <tbody>
            <tr><td rowspan="4">tall</td><td>a</td></tr>
            <tr><td>b</td></tr>
          </tbody>
        </table>'''
        table = self.pipeline_table(fragment)
        self.assert_valid_repaired_table(table)
        tall = table.xpath('.//td[@rowspan]')[0]
        self.assertLessEqual(_parse_int(tall.get('rowspan'), 1), 2)


class TestEmptyRowsRemoved(TablePipelineTestCase):
    """Rows with no starting cells are removed (PG #57555 spacer rows)."""

    def test_drop_row_fully_covered_by_rowspan(self):
        fragment = '''
        <table>
          <colgroup><col/><col/><col/></colgroup>
          <tbody>
            <tr><td rowspan="2">span</td><td>a</td><td>b</td></tr>
            <tr></tr>
            <tr><td>c</td><td>d</td><td>e</td></tr>
          </tbody>
        </table>'''
        table = self.pipeline_table(fragment)
        self.assert_valid_repaired_table(table)
        self.assertEqual(len(table.xpath('./tbody/tr')), 2)

    def test_spacer_row_with_single_cell_expanded_not_removed(self):
        fragment = '''
        <table>
          <colgroup><col/><col/><col/></colgroup>
          <tbody>
            <tr><td>hdr</td><td>h2</td><td>h3</td></tr>
            <tr><td>spacer</td></tr>
          </tbody>
        </table>'''
        table = self.pipeline_table(fragment)
        self.assert_valid_repaired_table(table)
        self.assertEqual(len(table.xpath('./tbody/tr')), 2)


class TestRowspanGapRowWidth(TablePipelineTestCase):
    """Regression for PG #45460: row width must include non-contiguous rowspan slots."""

    def test_perm_row_with_internal_gap_and_trailing_rowspan(self):
        # Row 0: rowspan on most columns; col 1 is row-0-only, leaving col 1 free on row 1.
        # Row 1: a single Perm cell lands in that gap; cols 2+ are still rowspan-covered.
        fragment = '''
        <table>
          <tbody>
            <tr>
              <td rowspan="2">A</td>
              <td>B</td>
              <td rowspan="2">C</td><td rowspan="2">D</td><td rowspan="2">E</td>
              <td rowspan="2">F</td><td rowspan="2">G</td><td rowspan="2">H</td>
              <td rowspan="2">I</td><td rowspan="2">J</td><td rowspan="2">K</td>
              <td rowspan="2">L</td><td rowspan="2">M</td><td rowspan="2">N</td>
            </tr>
            <tr><td>Perm</td></tr>
          </tbody>
        </table>'''
        doc, table = run_table_pipeline(fragment)
        self.assert_valid_repaired_table(table)
        max_cols, row_widths, _, _, _ = form_grid(table)
        self.assertEqual(max_cols, 14)
        self.assertEqual(len(set(row_widths)), 1)
        perm_row = table.xpath('./tbody/tr')[1]
        self.assertEqual(len(perm_row.xpath('./td')), 1)
        self.assertEqual((perm_row.xpath('./td')[0].text or '').strip(), 'Perm')
        self.assertFalse(any(_is_padding_cell(c) for c in perm_row.xpath('./td')))
        self.assert_table_passes_nu(doc)


class TestSpanParsing(TablePipelineTestCase):
    """WHATWG-style leading-digit span parsing and colspan cap."""

    def test_parse_leading_digits(self):
        self.assertEqual(tr._parse_int('2px'), 2)
        self.assertEqual(tr._parse_int('  +12abc'), 12)
        self.assertEqual(tr._parse_int('  7'), 7)
        self.assertIsNone(tr._parse_int('px2'))
        self.assertIsNone(tr._parse_int(''))
        self.assertEqual(tr._positive_span('2px'), 2)
        self.assertEqual(tr._positive_span('100000'), tr.MAX_SPAN)

    def test_colspan_2px_normalized_on_cell(self):
        cell = etree.Element('td', colspan='2px')
        tr._normalize_cell_spans(cell)
        self.assertEqual(cell.get('colspan'), '2')

    def test_huge_colspan_capped_on_cell(self):
        cell = etree.Element('td', colspan='100000')
        tr._normalize_cell_spans(cell)
        self.assertEqual(cell.get('colspan'), str(tr.MAX_SPAN))

    def test_huge_col_and_colgroup_span_capped(self):
        bare_colgroup = etree.Element('table')
        cg_span = etree.SubElement(bare_colgroup, 'colgroup')
        cg_span.set('span', '100000')
        tr._normalize_column_spans(bare_colgroup)
        self.assertEqual(cg_span.get('span'), str(tr.MAX_SPAN))

        with_col = etree.Element('table')
        cg_cols = etree.SubElement(with_col, 'colgroup')
        col_el = etree.SubElement(cg_cols, 'col')
        col_el.set('span', '100000')
        tr._normalize_column_spans(with_col)
        self.assertEqual(col_el.get('span'), str(tr.MAX_SPAN))
        self.assertEqual(tr._positive_span('100000'), tr.MAX_SPAN)


class TestPaddingWithComments(TablePipelineTestCase):
    """Padding cells must insert after real cells, not at a comment-only index."""

    def test_padding_after_last_cell_when_comment_in_tr(self):
        fragment = '''
        <table>
          <colgroup><col/><col/><col/></colgroup>
          <tbody>
            <tr><td>A</td><!-- note --><td>B</td></tr>
          </tbody>
        </table>'''
        table = self.pipeline_table(fragment)
        self.assert_valid_repaired_table(table)
        row = table.xpath('./tbody/tr')[0]
        cells = row.xpath('./td')
        self.assertEqual(len(cells), 3)
        self.assertEqual((cells[0].text or '').strip(), 'A')
        self.assertEqual((cells[1].text or '').strip(), 'B')
        self.assertTrue(_is_padding_cell(cells[2]))
        b_index = list(row).index(cells[1])
        pad_index = list(row).index(cells[2])
        self.assertLess(b_index, pad_index)

    def test_two_trailing_padding_cells_keep_order(self):
        fragment = '''
        <table>
          <colgroup><col/><col/><col/></colgroup>
          <tbody>
            <tr><td>A</td></tr>
          </tbody>
        </table>'''
        table = self.pipeline_table(fragment)
        self.assert_valid_repaired_table(table)
        cells = table.xpath('./tbody/tr/td')
        self.assertEqual(len(cells), 3)
        self.assertEqual((cells[0].text or '').strip(), 'A')
        self.assertTrue(_is_padding_cell(cells[1]))
        self.assertTrue(_is_padding_cell(cells[2]))


class TestZeroSpanNormalization(TablePipelineTestCase):
    """Invalid zero spans become 1 (rowspan="0" is preserved)."""

    def test_colspan_zero_removed_or_becomes_one(self):
        fragment = '''
        <table><tbody><tr><td colspan="0">x</td><td>y</td></tr></tbody></table>'''
        table = self.pipeline_table(fragment)
        self.assert_valid_repaired_table(table)
        for cell in table.xpath('.//td'):
            if cell.get('colspan') is not None:
                self.assertGreater(_parse_int(cell.get('colspan'), 1), 0)

    def test_col_span_zero_on_col_element(self):
        fragment = '''
        <table>
          <colgroup><col span="0"/><col/></colgroup>
          <tbody><tr><td>a</td><td>b</td></tr></tbody>
        </table>'''
        table = self.pipeline_table(fragment)
        self.assert_valid_repaired_table(table)
        self.assertEqual(count_column_markup(table), 2)


class TestRepairIdempotence(TablePipelineTestCase):
    """Second pass through the pipeline should not change a repaired table."""

    def test_idempotent_grid(self):
        fragment = '''
        <table>
          <colgroup><col/><col/></colgroup>
          <tbody>
            <tr><td>1</td><td>2</td><td>3</td></tr>
          </tbody>
        </table>'''
        doc, table1 = run_table_pipeline(fragment)
        snap1 = table_cell_snapshot(table1)
        _, table2 = run_html_pipeline(serialize(doc).decode('utf-8'))
        self.assertEqual(table_cell_snapshot(table2), snap1)


class TestNuValidationOptional(TablePipelineTestCase):
    """When vnu is available, repaired snippets should produce zero table diagnostics."""

    def test_ragged_fixture_validates(self):
        fragment = '''
        <table>
          <tbody>
            <tr><td>A</td><td>B</td></tr>
            <tr><td>C</td><td>D</td><td>E</td></tr>
          </tbody>
        </table>'''
        doc, table = run_table_pipeline(fragment)
        self.assert_valid_repaired_table(table)
        self.assert_table_passes_nu(doc)

    def test_phantom_column_fixture_validates(self):
        fragment = '''
        <table>
          <tbody>
            <tr><td colspan="2">T</td><td>X</td></tr>
          </tbody>
        </table>'''
        doc, table = run_table_pipeline(fragment)
        self.assert_valid_repaired_table(table)
        self.assert_table_passes_nu(doc)


if __name__ == '__main__':
    unittest.main()