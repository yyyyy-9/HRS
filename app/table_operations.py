"""Row and cell-level structured table patching for Agent plan/apply workflows.

Supports both enhanced `report-table` JSON blocks (preserving merged spans,
columnWidths, align, and verticalAlign) and GFM pipe tables, without forcing
Agents to rewrite entire multi-row table grids by hand.
"""
from __future__ import annotations

import json
import re
from typing import Any

from object_contracts import ContractError, validate_table
from pipe_table_contract import MAX_ROWS, parse_caption, split_cells

ALLOWED_PATCH_KEYS = frozenset({'caption', 'set_cells', 'append_rows', 'delete_rows'})
_FENCE_OPEN = re.compile(r'^( {0,3}(?:`{3,}|~{3,})[^\r\n]*)')
_FENCE_CLOSE = re.compile(r'^( {0,3}(?:`{3,}|~{3,})[ \t]*)$')


def _format_pipe_cell(value: str) -> str:
    """Format one GFM pipe-table cell matching web/pipe_tables.js:formatCell."""
    text = str(value)
    if '\r' in text or '\n' in text:
        raise ValueError('GFM 管道表单元格不支持换行，请先转换为 report-table 增强表')
    ticks = 0
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == '`':
            run = 1
            while i + run < n and text[i + run] == '`':
                run += 1
            if not ticks:
                ticks = run
            elif ticks == run:
                ticks = 0
            out.append(text[i:i + run])
            i += run
            continue
        if ch == '\\' and not ticks:
            j = i + 1
            while j < n and text[j] == '\\':
                j += 1
            count = j - i
            if j < n and text[j] == '|':
                out.append('\\' * (2 * count + 1) + '|')
                i = j + 1
                continue
            out.append('\\' * count)
            i = j
            continue
        if ch == '|' and not ticks:
            out.append('\\|')
        else:
            out.append(ch)
        i += 1
    return ''.join(out)


def _parse_patch(patch_spec: str | dict[str, Any]) -> dict[str, Any]:
    if isinstance(patch_spec, str):
        try:
            spec = json.loads(patch_spec)
        except json.JSONDecodeError as exc:
            raise ValueError(f'table-patch 必须为有效 JSON 对象：{exc}') from exc
    elif isinstance(patch_spec, dict):
        spec = patch_spec
    else:
        raise ValueError('table-patch 参数必须为 JSON 对象或 JSON 字符串')
    if not isinstance(spec, dict) or not spec:
        raise ValueError('table-patch 必须是非空 JSON 对象')
    unknown = set(spec) - ALLOWED_PATCH_KEYS
    if unknown:
        raise ValueError('table-patch 包含未知字段：' + ', '.join(sorted(unknown)))
    return spec


def _normalize_cell_index(value: Any, label: str, limit: int) -> int:
    if type(value) is not int or not (0 <= value < limit):
        raise ValueError(f'table-patch {label} 索引越界或无效：{value!r}（范围 0..{limit - 1}）')
    return value


def _extract_fenced_table_json(source: str) -> tuple[str, str, dict[str, Any]]:
    body = source.rstrip('\r\n')
    lines = body.splitlines()
    if len(lines) < 3:
        raise ValueError('report-table 围栏结构不完整')
    open_line = lines[0]
    close_line = lines[-1]
    if not _FENCE_OPEN.match(open_line) or not _FENCE_CLOSE.match(close_line):
        raise ValueError('report-table 围栏首尾行格式无效')
    payload = '\n'.join(lines[1:-1])
    obj = json.loads(payload)
    if not isinstance(obj, dict):
        raise ValueError('report-table 内容必须为 JSON 对象')
    return open_line, close_line, obj


def _cell_edits(spec, height, width):
    by_row = {}
    edits = spec.get('set_cells', [])
    if 'set_cells' in spec and (not isinstance(edits, list) or not edits):
        raise ValueError('set_cells 必须为非空数组')
    for i, edit in enumerate(edits):
        if not isinstance(edit, dict):
            raise ValueError(f'set_cells[{i}] 必须为对象')
        row = _normalize_cell_index(edit.get('row'), f'set_cells[{i}].row', height)
        col = _normalize_cell_index(edit.get('col'), f'set_cells[{i}].col', width)
        text = edit.get('text')
        if not isinstance(text, str) or len(text) > 30000:
            raise ValueError(f'set_cells[{i}].text 必须为不超过 30000 字的字符串')
        by_row.setdefault(row, {})[col] = text
    return by_row


def _row_changes(spec, height, width):
    deleted = spec.get('delete_rows', [])
    if 'delete_rows' in spec and (not isinstance(deleted, list) or not deleted):
        raise ValueError('delete_rows 必须为非空整数数组')
    deleted = {_normalize_cell_index(r, 'delete_rows', height) for r in deleted}
    if 0 in deleted:
        raise ValueError('delete_rows 不允许删除第 0 行表头')
    added = spec.get('append_rows', [])
    if 'append_rows' in spec and (not isinstance(added, list) or not added):
        raise ValueError('append_rows 必须为非空数组')
    if height - len(deleted) + len(added) > MAX_ROWS:
        raise ValueError(f'追加后表格行数超过上限 {MAX_ROWS}')
    for i, row in enumerate(added):
        if not isinstance(row, list) or len(row) != width:
            raise ValueError(f'append_rows[{i}] 列数必须等于 {width}')
    return deleted, added


def _owner_map(rows: list[list[Any]]) -> dict[tuple[int, int], tuple[int, int]]:
    owners: dict[tuple[int, int], tuple[int, int]] = {}
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            if cell is None:
                continue
            rs = cell.get('rowspan', 1)
            cs = cell.get('colspan', 1)
            for rr in range(r, r + rs):
                for cc in range(c, c + cs):
                    owners[(rr, cc)] = (r, c)
    return owners


def _patch_enhanced_table(source: str, spec: dict[str, Any], newline: str) -> str:
    open_line, close_line, obj = _extract_fenced_table_json(source)
    validate_table(obj)
    rows = obj['rows']
    cols = len(rows[0])
    deleted, added = _row_changes(spec, len(rows), cols)
    changed = bool(deleted or added or spec.get('caption', obj['caption']) != obj['caption'])
    if 'caption' in spec:
        obj['caption'] = spec['caption']

    owners = _owner_map(rows) if deleted else {}
    for r, edits in _cell_edits(spec, len(rows), cols).items():
        for c, text in edits.items():
            cell = rows[r][c]
            if cell is None:
                master = (owners or _owner_map(rows))[(r, c)]
                raise ValueError(f'单元格 ({r}, {c}) 属于合并占位 null，请改为修改主单元格 {master}')
            if cell['text'] != text:
                cell['text'] = text
                changed = True
    if not changed:
        return source
    for r in sorted(deleted, reverse=True):
        for c, cell in enumerate(rows[r]):
            if cell is not None and cell.get('rowspan', 1) > 1:
                raise ValueError(f'第 {r} 行包含跨行合并单元格，不能直接删除')
            if owners[r, c][0] != r:
                raise ValueError(f'第 {r} 行被第 {owners[r, c][0]} 行的纵向合并覆盖，不能直接删除')
        rows.pop(r)
    for row in added:
        rows.append([{'text': cell, 'rowspan': 1, 'colspan': 1} if isinstance(cell, str) else cell
                     for cell in row])
    validate_table(obj)
    formatted_json = json.dumps(obj, ensure_ascii=False, indent=2).replace('\n', newline)
    trailing = source[len(source.rstrip('\r\n')):]
    return f'{open_line}{newline}{formatted_json}{newline}{close_line}{trailing}'


_DOLLAR_AMOUNT = re.compile(r'\$[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?')


def _write_pipe_row(line: str, edits: dict[int, str]) -> str:
    """Replace cell interiors only. Check even the cells beyond the GFM display width."""
    spans = []
    cells = split_cells(line, spans=spans)
    expected = cells.copy()
    for col, value in edits.items():
        if col >= len(expected):
            expected.extend([''] * (col + 1 - len(expected)))
        expected[col] = value

    def splice():
        parts = []
        cursor = 0
        for col in sorted(edits):
            if col >= len(spans) or cells[col] == expected[col]:
                continue
            start, end = spans[col]
            raw = line[start:end]
            # Keep alignment padding even on hand-aligned or initially empty cells.
            left = len(raw) - len(raw.lstrip()) if raw.strip() else len(raw) // 2
            right = len(raw.rstrip()) if raw.strip() else left
            parts.extend((line[cursor:start + left], _format_pipe_cell(expected[col])))
            cursor = start + right
        end = spans[-1][1]
        parts.append(line[cursor:end])
        parts.extend(' | ' + _format_pipe_cell(value) for value in expected[len(cells):])
        parts.append(line[end:])
        return ''.join(parts)

    candidate = splice()
    if split_cells(candidate) == expected:
        return candidate
    # Only a complete, newly supplied dollar amount has an unambiguous literal
    # interpretation. Protect its opener when the next cell contains a formula.
    amounts = {col: '\\' + value for col, value in edits.items() if _DOLLAR_AMOUNT.fullmatch(value)}
    if amounts:
        for col, value in amounts.items():
            expected[col] = value
        candidate = splice()
        if split_cells(candidate) == expected:
            return candidate
    raise ValueError('单元格 Markdown 无法保持原列边界；请转义字面美元符号、闭合反引号，或使用增强表格')


def _patch_pipe_table(source, data, spec, newline):
    lines = source.splitlines(keepends=True)
    height, width = len(data['rows']), len(data['header'])
    deleted, added = _row_changes(spec, height, width)
    for row, edits in _cell_edits(spec, height, width).items():
        at = row + 1 if row else 0  # delimiter follows the header
        lines[at] = _write_pipe_row(lines[at], edits)
    caption_lines = lines[height + 1:]
    rows = [line for at, line in enumerate(lines[:height + 1]) if at - 1 not in deleted]
    for row in added:
        values = {}
        for col, cell in enumerate(row):
            if isinstance(cell, dict):
                if set(cell) - {'text', 'rowspan', 'colspan'} or any(
                    type(cell.get(key, 1)) is not int or cell.get(key, 1) != 1
                    for key in ('rowspan', 'colspan')
                ):
                    raise ValueError('管道表单元格仅支持普通文本，合并或其他属性需要增强表格')
                cell = cell.get('text')
            if not isinstance(cell, str) or len(cell) > 30000:
                raise ValueError('管道表追加行只支持不超过 30000 字的普通单元格')
            values[col] = cell
        rows.append(_write_pipe_row('|' + '  |' * width, values) + newline)

    if 'caption' in spec and spec['caption'] != data['caption']:
        title = spec['caption']
        if '\r' in title or '\n' in title:
            raise ValueError('GFM 表题须为单行字符串')
        title = title.strip()
        stable_id = data['id']
        fields = [part for part in (title, '{#' + stable_id + '}' if stable_id else '') if part]
        if fields:
            caption = ': ' + ' '.join(fields)
            if parse_caption(caption) != (title, stable_id):
                raise ValueError('表题末尾不能引入新的章节或表格标识')
            if caption_lines:
                previous = caption_lines[-1]
                caption_lines[-1] = caption + previous[len(previous.rstrip('\r\n')):]
            else:
                caption_lines = [caption + newline]
        else:
            caption_lines = []
    output = rows + caption_lines
    # A former last row needs a separator on append. Retain the original EOF
    # policy and preserve each pre-existing CRLF/LF elsewhere individually.
    if not source.endswith(('\r', '\n')):
        output[-1] = output[-1].rstrip('\r\n')
    return ''.join(line if i == len(output) - 1 or line.endswith(('\r', '\n')) else line + newline
                   for i, line in enumerate(output))


def apply_table_patch(
    block: dict[str, Any],
    patch_spec: str | dict[str, Any],
    *,
    newline: str = '\n',
) -> str:
    """Apply a row/cell-level patch to a parsed IR table block and return canonical Markdown."""
    if not isinstance(block, dict) or block.get('type') != 'table':
        raise ValueError('table-patch 目标必须为表格块（report-table 或 GFM 管道表）')
    spec = _parse_patch(patch_spec)
    if 'caption' in spec and (not isinstance(spec['caption'], str) or len(spec['caption']) > 300):
        raise ValueError('表题须为不超过 300 字的字符串')
    source = block['source']
    bom = '\ufeff' if source.startswith('\ufeff') else ''
    source = source[len(bom):]
    nl = '\r\n' if '\r\n' in source else newline
    kind = block.get('sourceKind')
    try:
        if kind == 'enhanced':
            return bom + _patch_enhanced_table(source, spec, nl)
        if kind == 'gfm-pipe':
            return bom + _patch_pipe_table(source, block['data'], spec, nl)
    except ContractError as exc:
        raise ValueError(str(exc)) from exc
    raise ValueError(f'不支持的表格类型：{kind!r}')
