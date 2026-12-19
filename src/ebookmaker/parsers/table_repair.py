#!/usr/bin/env python
#  -*- mode: python; indent-tabs-mode: nil; -*- coding: UTF8 -*-

"""
Repair HTML tables so the formed grid matches HTML5 / Nu expectations.

Each table is processed on its own. Nested tables keep their own rows,
cells, and columns.

Short rows are filled with empty ``<td>`` cells styled
``border: none; background: transparent;``. Those slots stay visually
empty: neighboring cells and the table keep their borders, including
under ``border-collapse: collapse``. ``border: hidden`` is unused here
because it would suppress adjacent borders.

Repair runs in ``HTMLParser._to_xhtml11()`` and leaves stylesheets
alone. Later attribute-to-CSS conversion and ``HTMLWriter`` ``rules`` /
``frame`` classes can still target every ``td``. The inline padding
style keeps those extra cells from drawing a box, unless an author
rule uses ``!important``.
"""

import re

from lxml import etree

from libgutenberg.GutenbergGlobals import NS
from ebookmaker.utils import add_style, xpath

PADDING_STYLE = 'border: none; background: transparent;'
MAX_COLSPAN = 1000
_SPAN_DIGITS = re.compile(r'^[ \t\n\r\f\v]*\+?(\d+)')


def _local(elem):
    if elem.tag is etree.Comment:
        return None
    return etree.QName(elem).localname


def _children(elem, *localnames):
    wanted = set(localnames)
    return [child for child in elem if _local(child) in wanted]


def _parse_int(value):
    """Parse leading ASCII digits the way WHATWG / Nu treat span attributes."""
    if value is None:
        return None
    match = _SPAN_DIGITS.match(str(value))
    if not match:
        return None
    return int(match.group(1))


def _positive_span(value, default=1):
    """Effective span for ``<col>`` / ``<colgroup>`` (capped like ``colspan``)."""
    parsed = _parse_int(value)
    if parsed is None or parsed < 1:
        return default
    return min(parsed, MAX_COLSPAN)


def _positive_colspan(value, default=1):
    parsed = _parse_int(value)
    if parsed is None or parsed < 1:
        return default
    return min(parsed, MAX_COLSPAN)


def _set_or_drop(elem, attr, value, drop_at=1):
    if value == drop_at:
        if attr in elem.attrib:
            del elem.attrib[attr]
    else:
        elem.set(attr, str(value))


def _normalize_cell_spans(cell):
    raw_colspan = cell.get('colspan')
    if raw_colspan is not None:
        parsed = _parse_int(raw_colspan)
        if parsed is None or parsed < 1:
            _set_or_drop(cell, 'colspan', 1)
        else:
            effective = min(parsed, MAX_COLSPAN)
            if effective == 1:
                _set_or_drop(cell, 'colspan', 1)
            elif str(effective) != raw_colspan.strip():
                cell.set('colspan', str(effective))

    raw_rowspan = cell.get('rowspan')
    if raw_rowspan is None:
        return
    parsed = _parse_int(raw_rowspan)
    if parsed == 0:
        if raw_rowspan != '0':
            cell.set('rowspan', '0')
        return
    if parsed is None or parsed < 1:
        del cell.attrib['rowspan']
        return
    if str(parsed) != raw_rowspan:
        cell.set('rowspan', str(parsed))


def _normalize_column_spans(table):
    for colgroup in _children(table, 'colgroup'):
        cols = _children(colgroup, 'col')
        raw = colgroup.get('span')
        if raw is not None:
            parsed = _parse_int(raw)
            if cols:
                del colgroup.attrib['span']
            elif parsed is None or parsed < 1:
                del colgroup.attrib['span']
            else:
                effective = min(parsed, MAX_COLSPAN)
                if effective == 1:
                    del colgroup.attrib['span']
                elif str(effective) != raw.strip():
                    colgroup.set('span', str(effective))
        for col in cols:
            raw_span = col.get('span')
            if raw_span is None:
                continue
            parsed = _parse_int(raw_span)
            if parsed is None or parsed < 1:
                del col.attrib['span']
            else:
                effective = min(parsed, MAX_COLSPAN)
                if effective == 1:
                    del col.attrib['span']
                elif str(effective) != raw_span.strip():
                    col.set('span', str(effective))


def _rowspan_extent(cell, rows_in_group, row_index):
    raw = cell.get('rowspan')
    if raw is None:
        return 1
    parsed = _parse_int(raw)
    if parsed == 0:
        return max(1, rows_in_group - row_index)
    if parsed is None or parsed < 1:
        return 1
    return parsed


def _form_group(group):
    """Place cells in one row group. Returns row dicts with width and starts."""
    rows = _children(group, 'tr')
    rows_in_group = len(rows)
    occupied = {}
    formed = []
    placements = []

    for ri, tr in enumerate(rows):
        col = 0
        starts = []

        def slot_taken(c, row=ri):
            return occupied.get((row, c)) is not None

        for cell in _children(tr, 'td', 'th'):
            while slot_taken(col):
                col += 1
            colspan = _positive_colspan(cell.get('colspan'), 1)
            rowspan = _rowspan_extent(cell, rows_in_group, ri)
            remaining = rows_in_group - ri
            if cell.get('rowspan') != '0':
                rowspan = min(rowspan, remaining)
            starts.append(col)
            placements.append({
                'cell': cell,
                'tr': tr,
                'group': group,
                'row': ri,
                'col': col,
                'colspan': colspan,
                'rowspan': rowspan,
            })
            for dr in range(rowspan):
                for dc in range(colspan):
                    occupied[(ri + dr, col + dc)] = cell
            col += colspan

        occupied_cols = {c for (r, c) in occupied if r == ri}
        width = (max(occupied_cols) + 1) if occupied_cols else 0
        formed.append({
            'tr': tr,
            'group': group,
            'row': ri,
            'width': width,
            'starts': starts,
            'occupied_cols': occupied_cols,
        })
    return formed, placements, occupied


def _form_table(table):
    groups = _children(table, 'thead', 'tbody', 'tfoot')
    rows = []
    placements = []
    occupied = {}
    for group in groups:
        formed, placed, group_occupied = _form_group(group)
        rows.extend(formed)
        placements.extend(placed)
        occupied.update(group_occupied)
    return rows, placements, occupied


def _column_markup_slots(table):
    """Expand col/colgroup markup into one slot descriptor per column."""
    slots = []
    for colgroup in _children(table, 'colgroup'):
        cols = _children(colgroup, 'col')
        if cols:
            for col in cols:
                span = _positive_span(col.get('span'), 1)
                slots.extend([('col', col, colgroup)] * span)
        else:
            span = _positive_span(colgroup.get('span'), 1)
            slots.extend([('colgroup', colgroup, colgroup)] * span)
    return slots


def _column_markup_width(table):
    return len(_column_markup_slots(table))


def _normalize_spans(table):
    _normalize_column_spans(table)
    for group in _children(table, 'thead', 'tbody', 'tfoot'):
        for tr in _children(group, 'tr'):
            for cell in _children(tr, 'td', 'th'):
                _normalize_cell_spans(cell)


def _decrement_rowspan_across(cell, row_index, removed_index, rows_in_group):
    raw = cell.get('rowspan')
    if raw is None:
        return
    if raw == '0':
        return
    extent = _rowspan_extent(cell, rows_in_group, row_index)
    if row_index < removed_index < row_index + extent:
        _set_or_drop(cell, 'rowspan', extent - 1)


def _remove_unstarted_rows(table):
    for group in _children(table, 'thead', 'tbody', 'tfoot'):
        while True:
            formed, placements, _occupied = _form_group(group)
            empty = [row for row in formed if not row['starts']]
            if not empty:
                break
            target = empty[-1]
            removed_index = target['row']
            rows_in_group = len(formed)
            for place in placements:
                if place['row'] < removed_index:
                    _decrement_rowspan_across(
                        place['cell'], place['row'], removed_index, rows_in_group
                    )
            group.remove(target['tr'])


def _clamp_rowspans(table):
    for group in _children(table, 'thead', 'tbody', 'tfoot'):
        rows = _children(group, 'tr')
        rows_in_group = len(rows)
        for ri, tr in enumerate(rows):
            remaining = rows_in_group - ri
            for cell in _children(tr, 'td', 'th'):
                raw = cell.get('rowspan')
                if raw is None or raw == '0':
                    continue
                parsed = _parse_int(raw)
                if parsed is None or parsed <= 1:
                    continue
                if parsed > remaining:
                    _set_or_drop(cell, 'rowspan', remaining)


def _collapse_column_markup(table, column_index):
    slots = _column_markup_slots(table)
    if column_index >= len(slots):
        return
    kind, elem, colgroup = slots[column_index]
    if kind == 'col':
        span = _positive_span(elem.get('span'), 1)
        if span > 1:
            _set_or_drop(elem, 'span', span - 1)
        else:
            colgroup.remove(elem)
            if not _children(colgroup, 'col') and colgroup.getparent() is table:
                table.remove(colgroup)
    else:
        span = _positive_span(elem.get('span'), 1)
        if span > 1:
            _set_or_drop(elem, 'span', span - 1)
        elif elem.getparent() is table:
            table.remove(elem)


def _collapse_unstarted_columns(table):
    while True:
        rows, placements, _occupied = _form_table(table)
        if not rows:
            return
        max_cols = max(row['width'] for row in rows)
        started = set()
        for place in placements:
            started.add(place['col'])
        phantom = [c for c in range(max_cols) if c not in started]
        if not phantom:
            return
        column_index = max(phantom)
        for place in placements:
            start = place['col']
            colspan = place['colspan']
            if start < column_index < start + colspan:
                _set_or_drop(place['cell'], 'colspan', colspan - 1)
        _collapse_column_markup(table, column_index)


def _pad_short_rows(table, table_width):
    for group in _children(table, 'thead', 'tbody', 'tfoot'):
        formed, placements, occupied = _form_group(group)
        for row in formed:
            ri = row['row']
            tr = row['tr']
            occupied_cols = set(row['occupied_cols'])
            missing_cols = [c for c in range(table_width) if c not in occupied_cols]
            if not missing_cols:
                continue
            cell_col = {
                place['cell']: place['col']
                for place in placements
                if place['row'] == ri
            }
            children = _children(tr, 'td', 'th')
            for col in missing_cols:
                td = etree.Element(NS.xhtml.td)
                add_style(td, PADDING_STYLE)
                inserted = False
                for idx, child in enumerate(children):
                    if cell_col.get(child, table_width) >= col:
                        tr.insert(tr.index(child), td)
                        children.insert(idx, td)
                        inserted = True
                        break
                if not inserted:
                    if children:
                        tr.insert(tr.index(children[-1]) + 1, td)
                    else:
                        tr.append(td)
                    children.append(td)
                occupied_cols.add(col)
                occupied[(ri, col)] = td


def _sync_column_markup(table, table_width):
    markup_width = _column_markup_width(table)
    if markup_width == 0 or markup_width >= table_width:
        return
    colgroups = _children(table, 'colgroup')
    if not colgroups:
        colgroup = etree.Element(NS.xhtml.colgroup)
        table.insert(0, colgroup)
        colgroups = [colgroup]
    last = colgroups[-1]
    for _ in range(table_width - markup_width):
        etree.SubElement(last, NS.xhtml.col)


def repair_table(table):
    """Repair one table in place using only its direct row groups and columns."""
    _normalize_spans(table)
    _remove_unstarted_rows(table)
    _clamp_rowspans(table)
    _collapse_unstarted_columns(table)

    rows, _, _ = _form_table(table)
    max_row_width = max((row['width'] for row in rows), default=0)
    table_width = max(max_row_width, _column_markup_width(table))
    if table_width <= 0:
        return
    _pad_short_rows(table, table_width)
    _sync_column_markup(table, table_width)


def repair_tables(xhtml):
    """Repair every table in the document, innermost tables first."""
    tables = xpath(xhtml, '//xhtml:table')
    for table in reversed(tables):
        repair_table(table)
