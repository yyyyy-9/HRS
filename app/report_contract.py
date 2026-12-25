"""Engineering report source contract v1 and deterministic block IR.

Only Python stdlib; safe to import from the offline editor and future DOCX assembler.
This parser deliberately validates the engineering extensions rather than claiming a
complete CommonMark/GFM AST. Markdown paragraphs remain exact source ranges.
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any

from asset_paths import ASSET, asset_file, normalize_asset
from equation_contract import parse_equation
from html_assets import references as html_image_references
from interface_types import SourceSnapshot
from object_contracts import (
    EMF_ASSET,
    GROUP_CLOSE,
    GROUP_IMAGE,
    GROUP_OPEN,
    ID,
    SOURCE_ASSET,
    ContractError,
    check_object_id as _check_id,
    parse_image_group as _parse_image_group,
    validate_figure as _validate_figure,
    validate_table as _validate_table,
)
from pipe_table_contract import parse_at as parse_pipe_table_at
from reference_context import (
    BLOCK_TAGS,
    extract_image_destination,
    label_key,
    masked_context,
)

FORMAT = 'engineering-report-v1'
IR_VERSION = 'engineering-report-ir-v1'
FENCE_OPEN = re.compile(r'^ {0,3}(`{3,}|~{3,})([^\r\n]*)$')
HEADING = re.compile(r'^ {0,3}(#{1,6})(?:[ \t]+|$)(.*?)(?:[ \t]+#+[ \t]*)?$')
SETEXT = re.compile(r'^ {0,3}(=+|-+) *\r?$', re.M)
THEMATIC_BREAK = re.compile(r' {0,3}(?:(?:- *){3,}|(?:\* *){3,}|(?:_ *){3,})')
LIST_ITEM = re.compile(r' {0,3}(?:[-+*]|\d{1,9}[.)])(?:[ \t]+|$)')
QUOTE_MARKER = re.compile(r' {0,3}>[ \t]?')
FOOTNOTE_DEF = re.compile(r'^ {0,3}\[\^[A-Za-z0-9_\u4e00-\u9fff-]{1,80}\]:')
BLOCK_TAG = re.compile(r'</?(?:' + BLOCK_TAGS + r')(?= |/?>|$)', re.I)
RAW_ELEMENT = re.compile(r'<(pre|script|style|textarea)(?=[\s>]|$)', re.I)
HTML_ATTRIBUTE = r""" +[a-zA-Z:_][\w.:-]*(?: *= *(?:"[^"\n]*"|'[^'\n]*'|[^\s"'=<>\x60]+))?"""
STANDALONE_TAG = re.compile(r'(?:<[a-z][\w-]*(?:' + HTML_ATTRIBUTE + r')* */?>|</[a-z][\w-]* *>)\s*$', re.I)
# A link definition can consume the following destination and/or title line,
# so the next paragraph can start without a blank line (Marked's block.def).
LINK_DEFINITION = re.compile(
    r" {0,3}\[(?P<label>(?!\s*\])(?:\\.|[^\[\]\\])+)\]:[ \t]*(?:\r?\n[ \t]*)?<?(?P<url>[^\s>]+)>?"
    r"(?:(?:[ \t]+|[ \t]*\r?\n[ \t]*)"
    r"""(?P<title>"(?:\\.|[^"\\\r\n]|\r?\n(?=[^\r\n]))*"|'(?:\\.|[^'\\\r\n]|\r?\n(?=[^\r\n]))*'|\([^()\r\n]*\)))?"""
    r"[ \t]*(?=\r?\n|$)"
)
# IDs use ASCII, so adjoining Chinese text does not become part of the ID.
REF = re.compile(r'(?<![A-Za-z0-9_\\-])@(fig|tbl|sec|eq):([A-Za-z][A-Za-z0-9_-]{0,63})(?![A-Za-z0-9_-])')
SECTION_ANCHOR = re.compile(r'[ \t]+\{#([^{}\s]+)\}[ \t]*$')
IMAGE = re.compile(
    r'!\[[^\]]*\]\((assets/[A-Za-z0-9][A-Za-z0-9_.-]{0,120}\.(?:png|jpe?g|gif|webp|svg))(?:\s+"[^"]*")?\)',
    re.I,
)
LIST_MARKER = re.compile(r'^ {0,3}<!-- hrs:list style=([A-Za-z-]+) -->[ \t]*$')
LIST_STYLES = {'bullet', 'decimal', 'lower-alpha', 'paren-decimal', 'paren-lower-alpha'}


def validate_table(obj: Any) -> dict[str, Any]:
    return _validate_table(obj)


def validate_figure(obj: Any) -> dict[str, Any]:
    return _validate_figure(obj)


def parse_image_group(source: str) -> dict[str, Any]:
    return _parse_image_group(source)


def _setext_level(raw: str) -> int:
    """Fast character check equivalent to `SETEXT.fullmatch(raw.rstrip('\\r\\n'))`."""
    s = raw.lstrip(' ')
    if not s or s[0] not in '=-' or len(raw) - len(s) > 3:
        return 0
    core = s.rstrip(' \r\n')
    if not core or core.lstrip(core[0]):
        return 0
    return 1 if core[0] == '=' else 2


def _has_setext_underline(text: str, lines: list[str]) -> bool:
    if len(lines) < 2:
        return False
    if '\n=' not in text and '\n-' not in text and not ('\n ' in text and ('=' in text or '-' in text)):
        return False
    return any(_setext_level(raw) for raw in lines[1:])


def _html_block(lines, index, stripped, buffer, list_indent):
    """Find a top-level Marked HTML block before looking for HRS objects or headings."""
    raw = RAW_ELEMENT.match(stripped)
    if raw:
        terminator = '</' + raw[1].lower() + '>'
    elif stripped.startswith('<!--') and not stripped.startswith(('<!-->', '<!--->')):
        terminator = '-->'
    elif stripped.startswith('<?'):
        terminator = '?>'
    elif stripped.upper().startswith('<![CDATA['):
        terminator = ']]>'
    elif re.match(r'<![A-Za-z]', stripped):
        terminator = '>'
    else:
        if not BLOCK_TAG.match(stripped):
            if not STANDALONE_TAG.fullmatch(stripped):
                return None
            previous = buffer[-1].rstrip('\r\n') if buffer else ''
            if previous.strip() and not (
                HEADING.match(previous)
                or THEMATIC_BREAK.fullmatch(previous)
                or _setext_level(previous)
                or LINK_DEFINITION.fullmatch(previous)
            ):
                return None  # An ordinary inline tag cannot interrupt a paragraph.
        terminator = None

    following = index
    while following < len(lines):
        line = lines[following]
        if (
            list_indent
            and following > index
            and line.strip()
            and len(line) - len(line.lstrip(' ')) < list_indent
        ):
            return following, None  # The list item ended, taking its HTML block with it.
        if not terminator and not line.strip():
            break
        following += 1
        if terminator and terminator in line.lower():
            return following, None
    return following, None if list_indent else terminator


def _peel_quote_prefix(line: str, max_depth: int | None = None) -> tuple[int, int]:
    """Return `(depth, offset)` after stripping leading blockquote `>` markers."""
    depth = 0
    pos = 0
    while max_depth is None or depth < max_depth:
        qm = QUOTE_MARKER.match(line, pos)
        if not qm:
            break
        depth += 1
        pos = qm.end()
    return depth, pos


def _blockquote_html_terminator(stripped: str) -> str | None:
    """Return HTML block terminator inside a blockquote ('' for blank-line close), or None."""
    raw = RAW_ELEMENT.match(stripped)
    if raw:
        return '</' + raw[1].lower() + '>'
    if stripped.startswith('<!--') and not stripped.startswith(('<!-->', '<!--->')):
        return '-->'
    if stripped.startswith('<?'):
        return '?>'
    if stripped.upper().startswith('<![CDATA['):
        return ']]>'
    if re.match(r'<![A-Za-z]', stripped):
        return '>'
    if BLOCK_TAG.match(stripped):
        return ''
    return None


def _setext_headings(text: str, lines: list[str], first_line: int, on_definition=None) -> dict[int, int]:
    """Locate top-level underlined headings and link definitions between IR objects.

    The shipped Marked lexer recognizes a single title line at a block boundary.
    Footnote definitions (`hrsFootnoteDef`) and multiline paragraphs do not turn
    into Setext headings when followed by `---` or `===`. Link definitions inside
    blockquotes (at a blockquote paragraph boundary, outside nested fenced/indented
    code and HTML blocks) match Marked's hoisting rules without changing heading
    state based on whether `on_definition` is supplied.
    """
    found: dict[int, int] = {}
    paragraph = False
    list_indent = 0
    quote_depth = 0
    quote_paragraph = False
    quote_fence: tuple[str, int, int] | None = None  # (marker_char, min_len, depth)
    quote_html: tuple[str, int] | None = None        # (terminator_or_empty, depth)
    offset = 0
    definition_end = 0
    for index, raw in enumerate(lines):
        start = offset
        offset += len(raw)
        if start < definition_end:
            continue
        line = raw.rstrip('\r\n')
        if index == 0 and first_line == 1 and line.startswith('\ufeff'):
            line = line[1:]
            start += 1
        stripped = line.lstrip(' ')
        indent = len(line) - len(stripped)
        if not stripped.strip():
            paragraph = False
            quote_depth = 0
            quote_paragraph = False
            quote_fence = None
            quote_html = None
            continue
        if index - 1 in found:  # Underline of the previously consumed title.
            paragraph = False
            continue
        if list_indent and not paragraph and indent >= list_indent:
            continue
        if not paragraph:
            list_indent = 0
        if indent >= 4 or stripped.startswith('\t'):
            continue  # Indented code, or continuation of the preceding paragraph/footnote.
        first_char = stripped[0]
        if first_char == '>':
            depth, pos = _peel_quote_prefix(line)
            if quote_fence is not None and depth < quote_fence[2]:
                quote_fence = None
                quote_paragraph = False
            if quote_html is not None and depth < quote_html[1]:
                quote_html = None
                quote_paragraph = False
            if quote_fence is not None:
                _, fence_pos = _peel_quote_prefix(line, quote_fence[2])
                fence_body = line[fence_pos:].lstrip(' ')
                if (
                    len(line[fence_pos:]) - len(fence_body) <= 3
                    and fence_body.startswith(quote_fence[0] * quote_fence[1])
                    and not fence_body.rstrip(' \t').lstrip(quote_fence[0])
                ):
                    quote_fence = None
                    quote_paragraph = False
                paragraph = True
                list_indent = 0
                continue
            if quote_html is not None:
                term, html_depth = quote_html
                _, html_pos = _peel_quote_prefix(line, html_depth)
                html_body = line[html_pos:]
                if term == '':
                    if not html_body.strip():
                        quote_html = None
                        quote_paragraph = False
                        paragraph = False
                        list_indent = 0
                        continue
                elif term in html_body.lower():
                    quote_html = None
                    quote_paragraph = False
                paragraph = True
                list_indent = 0
                continue
            if depth != quote_depth:
                quote_depth = depth
                quote_paragraph = False
            inner = line[pos:]
            if not inner.strip():
                quote_paragraph = False
                paragraph = False
                list_indent = 0
                continue
            inner_stripped = inner.lstrip(' ')
            inner_indent = len(inner) - len(inner_stripped)
            if not quote_paragraph and (inner_indent >= 4 or inner_stripped.startswith('\t')):
                paragraph = True
                list_indent = 0
                continue
            if inner_indent <= 3 and inner_stripped.startswith(('```', '~~~')):
                fm = FENCE_OPEN.match(inner)
                if fm and not (fm[1][0] == '`' and '`' in fm[2]):
                    quote_fence = (fm[1][0], len(fm[1]), depth)
                    quote_paragraph = False
                    paragraph = True
                    list_indent = 0
                    continue
            if inner_indent <= 3 and inner_stripped.startswith('<'):
                term = _blockquote_html_terminator(inner_stripped)
                if term is not None:
                    if not (term and term in inner_stripped.lower()):
                        quote_html = (term, depth)
                    quote_paragraph = False
                    paragraph = True
                    list_indent = 0
                    continue
            if not quote_paragraph and inner_indent <= 3 and inner_stripped.startswith('['):
                definition = LINK_DEFINITION.match(text, start + pos)
                if definition and '\n' not in definition[0] and '\r' not in definition[0]:
                    definition_end = definition.end()
                    if on_definition is not None and not definition['label'].startswith('^'):
                        on_definition(definition)
                    # Stay in blockquote context regardless of `on_definition`, so a
                    # following lazy line cannot turn into a top-level Setext heading.
                    paragraph = True
                    list_indent = 0
                    continue
            if inner_indent <= 3 and (
                (inner_stripped[0] == '#' and HEADING.match(inner))
                or (inner_stripped[0] in '-*_' and THEMATIC_BREAK.fullmatch(inner))
                or (inner_stripped.startswith('[^') and FOOTNOTE_DEF.match(inner))
            ):
                quote_paragraph = False
                paragraph = True
                list_indent = 0
                continue
            quote_paragraph = True
            paragraph = True
            list_indent = 0
            continue
        if first_char == '[' and not FOOTNOTE_DEF.match(line):
            # Marked can continue a quote's definitions on unprefixed lines.
            # Keep the enclosing paragraph state for the next Setext decision.
            quote_boundary = quote_depth > 0 and not quote_paragraph and quote_fence is None and quote_html is None
            if not paragraph or quote_boundary:
                definition = LINK_DEFINITION.match(text, start)
                if definition:
                    definition_end = definition.end()
                    if on_definition is not None and not definition['label'].startswith('^'):
                        on_definition(definition)
                    continue
        quote_depth = 0
        quote_paragraph = False
        quote_fence = None
        quote_html = None
        if (
            (first_char == '#' and HEADING.match(line))
            or (first_char in '-*_' and THEMATIC_BREAK.fullmatch(line))
            or (stripped.startswith('[^') and FOOTNOTE_DEF.match(line))
        ):
            paragraph = False
            list_indent = 0
            continue
        item = LIST_ITEM.match(line) if first_char in '-+*0123456789' else None
        if item:
            list_indent = item.end()
            paragraph = True  # Also consumes lazy continuations until a block break.
            continue
        if not paragraph and index + 1 < len(lines):
            level = _setext_level(lines[index + 1])
            if level:
                found[index] = level
                continue
        paragraph = True
    return found


def _reference_mask(text: str) -> str:
    return masked_context(text)


class _DocumentAnalyzer:
    """Single-pass structural analyzer backing `report_contract.analyze`."""

    def __init__(self, markdown: str, assets: Path | None = None, *, image_edits=None) -> None:
        if not isinstance(markdown, str):
            raise ContractError('Markdown 应为文本')
        if len(markdown.encode('utf-8')) > 10 * 1024 * 1024:
            raise ContractError('Markdown 超过 10 MB')
        self.markdown = markdown
        self.assets = assets
        self.image_edits = image_edits
        self.total_utf16 = len(markdown.encode('utf-16-le')) >> 1
        self.has_astral = self.total_utf16 != len(markdown)
        self.lines = markdown.splitlines(keepends=True)
        # JavaScript/CodeMirror offsets count UTF-16 code units, including CRLF.
        self.line_starts = [0]
        self.char_starts = [0]
        if self.has_astral:
            for raw in self.lines:
                self.line_starts.append(self.line_starts[-1] + (len(raw.encode('utf-16-le')) >> 1))
                self.char_starts.append(self.char_starts[-1] + len(raw))
        else:
            pos = 0
            for raw in self.lines:
                pos += len(raw)
                self.line_starts.append(pos)
                self.char_starts.append(pos)
        self.blocks: list[dict[str, Any]] = []
        self.diagnostics: list[dict[str, Any]] = []
        self.ids: dict[str, int] = {}
        self.references: list[dict[str, Any]] = []
        self.assets_used: list[tuple[str, int, dict[str, Any]]] = []
        self.styled_lists: list[dict[str, Any]] = []
        self.scan_image_links = '![' in markdown and ']:' in markdown
        self.link_definitions: dict[str, tuple[str, int, int, str | None]] = {}
        self.link_pieces: list[tuple[str, int, list[tuple[int, int]]]] = []

    def u16_len(self, text: str) -> int:
        return (len(text.encode('utf-16-le')) >> 1) if self.has_astral else len(text)

    def line_range(self, line: int, start: int = 0, end: int | None = None) -> dict[str, int]:
        raw = self.lines[line - 1] if line <= len(self.lines) else ''
        actual_end = len(raw.rstrip('\r\n')) if end is None else end
        base = self.line_starts[min(line - 1, len(self.lines))]
        if not self.has_astral:
            return {'start': base + start, 'end': base + actual_end}
        return {
            'start': base + (len(raw[:start].encode('utf-16-le')) >> 1),
            'end': base + (len(raw[:actual_end].encode('utf-16-le')) >> 1),
        }

    def diag(
        self,
        severity: str,
        code: str,
        message: str,
        line: int,
        location: dict[str, Any] | None = None,
    ) -> None:
        self.diagnostics.append({
            'severity': severity,
            'code': code,
            'message': message,
            'line': line,
            **(location or self.line_range(line)),
        })

    def _add_object(self, kind: str, obj: dict[str, Any], line: int, location: dict[str, Any]) -> str:
        oid = obj['id']
        bk = 'table' if kind == 'report-table' else 'figure'
        loc = {**location, 'objectId': oid}
        if oid in self.ids:
            self.diag('error', 'DUPLICATE_ID', f'对象 ID 重复：{oid}（之前在第 {self.ids[oid]} 行）', line, loc)
        else:
            self.ids[oid] = line
        if not obj['caption'].strip():
            self.diag('warning', 'MISSING_CAPTION', f'{oid} 没有题注', line, loc)
        if bk == 'figure' and obj['kind'] == 'image':
            self.assets_used.append((obj['src'], line, loc))
            for key in ('vectorSource', 'rasterFallback', 'sourceAsset'):
                if obj.get(key):
                    self.assets_used.append((obj[key], line, loc))
        return bk

    def _record_image(self, url: str, line: int, location: dict[str, Any]) -> None:
        canonical = normalize_asset(url)
        if canonical:
            self.assets_used.append((canonical, line, location))
        else:
            self.diag(
                'error',
                'EXTERNAL_IMAGE',
                '图片路径不是本地 assets/ 文件：' + url[:80],
                line,
                {**location, 'imageSource': url},
            )

    def _record_image_span(self, url: str, piece: str, base: int, start: int, end: int) -> None:
        absolute_start = base + start
        line = bisect_right(self.char_starts, absolute_start)
        column = absolute_start - self.char_starts[line - 1]
        loc = self.line_range(line, column, column)
        loc['end'] = loc['start'] + self.u16_len(piece[start:end])
        self._record_image(url, line, loc)

    def _record_html_images(self, text: str, startline: int) -> None:
        if '<' in text and 'img' in text.lower():
            for url, relative_line, column, length in html_image_references(text):
                number = startline + relative_line - 1
                self._record_image(url, number, self.line_range(number, column, column + length))

    def _scan_prose_images_and_refs(
        self,
        piece: str,
        base: int,
        definition_ranges: list[tuple[int, int]] | None = None,
    ) -> list[str] | None:
        """Run one `masked_context` pass to gather both inline images and `@ref` masks."""
        has_ref = '@' in piece
        has_img = '![' in piece
        if not has_ref and not has_img:
            return None

        def collect_image(start: int, end: int, left: int, right: int) -> None:
            parsed = extract_image_destination(piece, left, right)
            if parsed is None:
                return
            url, target_left, target_right = parsed
            self._record_image_span(url, piece, base, start, end)
            if self.image_edits is not None:
                self.image_edits.append((base + target_left, base + target_right, url, '', ''))

        masked = masked_context(
            piece,
            definition_ranges=definition_ranges,
            on_image=collect_image if has_img else None,
            return_masked=has_ref,
        )
        return masked.splitlines(keepends=True) if has_ref else None

    def _flush_outside(self, text: str, startline: int) -> None:
        # Preserve all non-special Markdown, including inline math, verbatim.
        pending: list[str] = []
        pending_line = startline

        def flush() -> None:
            nonlocal pending
            if pending:
                self.blocks.append({'type': 'markdown', 'source': ''.join(pending), 'line': pending_line})
                pending = []

        piece_lines = text.splitlines(keepends=True)
        definition_ranges: list[tuple[int, int]] = []
        piece_start = self.char_starts[startline - 1]

        def remember_definition(match: re.Match[str]) -> None:
            definition_ranges.append(match.span())
            key = label_key(match['label'])
            self.link_definitions.setdefault(
                key,
                (
                    match['url'],
                    piece_start + match.start('url'),
                    piece_start + match.end('url'),
                    match['title'],
                ),
            )

        collect_definitions = self.scan_image_links and ']:' in text
        if collect_definitions or _has_setext_underline(text, piece_lines):
            setext = _setext_headings(
                text,
                piece_lines,
                startline,
                remember_definition if collect_definitions else None,
            )
        else:
            setext = {}
        reference_lines = self._scan_prose_images_and_refs(
            text,
            piece_start,
            definition_ranges if collect_definitions else None,
        )
        if self.scan_image_links and ('[' in text if self.image_edits is not None else '![' in text):
            self.link_pieces.append((text, piece_start, definition_ranges))
        self._record_html_images(text, startline)
        for index, raw in enumerate(piece_lines):
            line = startline + index
            if '<!--' in raw and re.match(r'^ {0,3}<!--\s*hrs:list\b', raw):
                matched = LIST_MARKER.fullmatch(raw.rstrip('\r\n'))
                style = matched[1] if matched else None
                next_line = piece_lines[index + 1].rstrip('\r\n') if index + 1 < len(piece_lines) else ''
                wanted = r'^ {0,3}[-+*][ \t]+' if style == 'bullet' else r'^ {0,3}[0-9]{1,9}[.)][ \t]+'
                if style not in LIST_STYLES or not re.match(wanted, next_line):
                    self.diag('error', 'INVALID_LIST_STYLE', '列表样式声明不合法或未紧接标准 Markdown 列表', line)
                else:
                    self.styled_lists.append({'style': style, 'line': line, **self.line_range(line)})
            syntax = raw[1:] if line == 1 and raw.startswith('\ufeff') else raw
            heading = HEADING.match(syntax.rstrip('\r\n')) if syntax.lstrip(' ').startswith('#') else None
            if heading or index in setext:
                flush()
                title = heading[2].strip() if heading else syntax.strip()
                level = len(heading[1]) if heading else setext[index]
                source = raw if heading else raw + piece_lines[index + 1]
                anchor = SECTION_ANCHOR.search(' ' + title) if '{#' in title else None
                section: dict[str, Any] = {
                    'type': 'heading',
                    'level': level,
                    'text': title,
                    'source': source,
                    'line': line,
                }
                if anchor:
                    oid = anchor[1]
                    section['text'] = (' ' + title)[:anchor.start()].strip()
                    location = {**self.line_range(line), 'objectId': oid}
                    try:
                        _check_id(oid, 'sec')
                        if not re.fullmatch(r'sec-[A-Za-z0-9_-]{1,60}', oid):
                            raise ContractError('章节 ID 必须符合 sec-… 的稳定标识规则')
                    except ContractError as exc:
                        self.diag('error', 'INVALID_SECTION_ID', str(exc), line, location)
                    else:
                        section['id'] = oid
                        if oid in self.ids:
                            self.diag(
                                'error',
                                'DUPLICATE_ID',
                                f'对象 ID 重复：{oid}（之前在第 {self.ids[oid]} 行）',
                                line,
                                location,
                            )
                        else:
                            self.ids[oid] = line
                        if not section['text']:
                            self.diag('warning', 'EMPTY_SECTION_TITLE', '引用章节标题为空', line, location)
                self.blocks.append(section)
                pending_line = line + 1
            elif index - 1 not in setext:
                if not pending:
                    pending_line = line
                pending.append(raw)
            if reference_lines is not None and '@' in raw:
                clean = reference_lines[index]
                if '@' in clean and not re.match(r'^\s{0,3}(?:>{0,1}\s*)?```', clean):
                    self.references.extend(
                        {'kind': m[1], 'target': m[2], 'line': line, **self.line_range(line, m.start(), m.end())}
                        for m in REF.finditer(clean)
                    )
        flush()

    def _handle_image_group(self, start: int) -> int:
        idx = start + 1
        while idx < len(self.lines) and not GROUP_CLOSE.fullmatch(self.lines[idx].rstrip('\r\n')):
            idx += 1
        closed = idx < len(self.lines)
        if closed:
            idx += 1
        source = ''.join(self.lines[start:idx])
        location = {'start': self.line_starts[start], 'end': self.line_starts[idx]}
        try:
            if not closed:
                raise ContractError('组图围栏未闭合')
            obj = parse_image_group(source[1:] if start == 0 and source.startswith('\ufeff') else source)
            oid = obj['id']
            obj_loc = {**location, 'objectId': oid}
            if oid in self.ids:
                self.diag('error', 'DUPLICATE_ID', f'对象 ID 重复：{oid}（之前在第 {self.ids[oid]} 行）', start + 1, obj_loc)
            else:
                self.ids[oid] = start + 1
            if not obj['caption']:
                self.diag('warning', 'MISSING_CAPTION', f'{oid} 没有题注', start + 1, obj_loc)
            for image in obj['images']:
                self.assets_used.append((image['src'], start + 1, obj_loc))
                for key in ('sourceAsset', 'rasterFallback'):
                    if image.get(key):
                        self.assets_used.append((image[key], start + 1, obj_loc))
            self.blocks.append({
                'type': 'image-group',
                'id': oid,
                'numbered': True,
                'data': obj,
                'source': source,
                'line': start + 1,
            })
        except ContractError as exc:
            self.diag('error', 'INVALID_IMAGE_GROUP', str(exc), start + 1, location)
            self.blocks.append({'type': 'invalid-object', 'source': source, 'line': start + 1})
        return idx

    def _handle_pipe_table(self, start: int, pipe: dict[str, Any]) -> int:
        idx = start + pipe['lines']
        source = pipe['source']
        if self.scan_image_links and ('[' in source if self.image_edits is not None else '![' in source):
            self.link_pieces.append((source, self.char_starts[start], []))
        oid = pipe['id']
        if oid:
            loc = {'start': self.line_starts[start], 'end': self.line_starts[idx], 'objectId': oid}
            if oid in self.ids:
                self.diag('error', 'DUPLICATE_ID', f'对象 ID 重复：{oid}', start + 1, loc)
            else:
                self.ids[oid] = start + 1
        ref_lines = self._scan_prose_images_and_refs(source, self.char_starts[start])
        if ref_lines is not None:
            for offset, clean in enumerate(ref_lines):
                if '@' in clean:
                    lineno = start + offset + 1
                    self.references.extend(
                        {'kind': m[1], 'target': m[2], 'line': lineno, **self.line_range(lineno, m.start(), m.end())}
                        for m in REF.finditer(clean)
                    )
        self.blocks.append({
            'type': 'table',
            'sourceKind': 'gfm-pipe',
            'numbered': True,
            **({'id': oid} if oid else {}),
            'data': pipe['data'],
            'source': source,
            'line': start + 1,
        })
        return idx

    def _handle_fence(self, start: int, match: re.Match[str]) -> int:
        token = match[1]
        language = match[2].strip().split(' ', 1)[0].lower()
        idx = start + 1
        data: list[str] = []
        close = re.compile(r'^ {0,3}' + re.escape(token[0]) + r'{' + str(len(token)) + r',}\s*$')
        while idx < len(self.lines) and not close.fullmatch(self.lines[idx].rstrip('\r\n')):
            data.append(self.lines[idx])
            idx += 1
        if idx >= len(self.lines):
            self.diag(
                'error',
                'UNCLOSED_FENCE',
                '代码围栏未闭合',
                start + 1,
                {'start': self.line_starts[start], 'end': self.line_starts[-1]},
            )
            self.blocks.append({'type': 'markdown', 'source': ''.join(self.lines[start:]), 'line': start + 1})
            return len(self.lines)
        idx += 1
        source = ''.join(self.lines[start:idx])
        body = ''.join(data)
        location = {'start': self.line_starts[start], 'end': self.line_starts[idx]}
        if language in ('report-table', 'report-figure'):
            try:
                obj = json.loads(body)
                obj = validate_table(obj) if language == 'report-table' else validate_figure(obj)
                typ = self._add_object(language, obj, start + 1, location)
                if typ == 'table':
                    unknown_cells = [
                        f'{ri + 1}:{ci + 1}:' + ','.join(sorted(set(cell) - {'text', 'rowspan', 'colspan'}))
                        for ri, row in enumerate(obj['rows'])
                        for ci, cell in enumerate(row)
                        if isinstance(cell, dict) and set(cell) - {'text', 'rowspan', 'colspan'}
                    ]
                    if unknown_cells:
                        self.diag(
                            'warning',
                            'UNSUPPORTED_OBJECT_FIELDS',
                            f'{obj["id"]} 存在未识别单元格字段：' + ', '.join(unknown_cells[:12]),
                            start + 1,
                            {**location, 'objectId': obj['id']},
                        )
                if obj.get('extensions'):
                    self.diag(
                        'warning',
                        'UNSUPPORTED_OBJECT_FIELDS',
                        f'{obj["id"]} 含当前编译器不认识的字段：' + ', '.join(sorted(obj['extensions'])),
                        start + 1,
                        {**location, 'objectId': obj['id']},
                    )
                self.blocks.append({
                    'type': typ,
                    'id': obj['id'],
                    **({'sourceKind': 'enhanced', 'numbered': True} if typ == 'table' else {'numbered': True}),
                    'data': obj,
                    'source': source,
                    'line': start + 1,
                })
            except (ValueError, TypeError, KeyError) as exc:
                self.diag('error', 'INVALID_OBJECT', f'{language}：{exc}', start + 1, location)
                self.blocks.append({'type': 'invalid-object', 'source': source, 'line': start + 1})
        elif language.startswith('report-'):
            self.diag('error', 'UNKNOWN_OBJECT', '未识别的工程对象：' + language, start + 1, location)
            self.blocks.append({'type': 'invalid-object', 'source': source, 'line': start + 1})
        else:
            self.blocks.append({
                'type': 'mermaid' if language == 'mermaid' else 'code',
                'language': language,
                'source': source,
                'body': body,
                'line': start + 1,
            })
        return idx

    def _scan_blocks(self) -> None:
        idx = 0
        buffer: list[str] = []
        buffer_start = 1
        scan_html = '<' in self.markdown
        list_indent = 0
        while idx < len(self.lines):
            line = self.lines[idx].rstrip('\r\n')
            if idx == 0 and line.startswith('\ufeff'):
                line = line[1:]
            lstripped = line.lstrip(' ')
            lead_spaces = len(line) - len(lstripped)
            html_opener = lstripped
            if scan_html and lstripped:
                item = LIST_ITEM.match(line) if lstripped[0] in '-+*0123456789' else None
                if item:
                    list_indent = item.end()
                    html_opener = line[list_indent:]
                elif lead_spaces < list_indent:
                    list_indent = 0
            maybe_eq = lead_spaces <= 3 and lstripped.startswith(('$$', '\\[', '<!--'))
            equation = (
                parse_equation(self.markdown, self.char_starts[idx])
                if (maybe_eq and re.match(r'^ {0,3}(?:\$\$|\\\[|<!-- hrs:eq\b)', line))
                else None
            )
            if equation:
                if buffer:
                    self._flush_outside(''.join(buffer), buffer_start)
                    buffer = []
                start = idx
                idx += len(equation['source'].splitlines(keepends=True))
                oid = equation['id']
                block: dict[str, Any] = {'type': 'equation', 'line': start + 1, **equation, 'numbered': True}
                if oid:
                    location = {'start': self.line_starts[start], 'end': self.line_starts[idx], 'objectId': oid}
                    if oid in self.ids:
                        self.diag('error', 'DUPLICATE_ID', f'对象 ID 重复：{oid}', start + 1, location)
                    else:
                        self.ids[oid] = start + 1
                self.blocks.append(block)
                continue
            if maybe_eq and re.match(r'^ {0,3}\\\[[ \t]*$', line):
                self.diag('error', 'UNCLOSED_DISPLAY_MATH', '\\[ 行间公式缺少完整的 \\] 结束行', idx + 1)
            if maybe_eq and re.match(r'^ {0,3}<!--\s*hrs:eq\b', line):
                self.diag('error', 'INVALID_EQUATION', '公式声明无效或未紧接完整的 $$ 块公式', idx + 1)
            if lead_spaces <= 3 and html_opener.startswith('<'):
                list_declaration = re.match(r'<!--\s*hrs:list\b', html_opener)
                html = (
                    _html_block(self.lines, idx, html_opener, buffer, list_indent)
                    if not (list_declaration and '-->' in line)
                    else None
                )
                if html:
                    if buffer:
                        self._flush_outside(''.join(buffer), buffer_start)
                        buffer = []
                    if list_declaration:
                        self.diag('error', 'INVALID_LIST_STYLE', '列表样式声明未闭合', idx + 1)
                    following, missing_close = html
                    source = ''.join(self.lines[idx:following])
                    self._record_html_images(source, idx + 1)
                    block = {'type': 'markdown', 'sourceKind': 'html', 'source': source, 'line': idx + 1}
                    if missing_close:
                        block['missingHtmlClose'] = missing_close
                    self.blocks.append(block)
                    idx = following
                    continue
            group = GROUP_OPEN.fullmatch(line) if (lead_spaces <= 3 and lstripped.startswith(':::')) else None
            if group and re.search(r'#fig-|layout-ncol', group[1]):
                if buffer:
                    self._flush_outside(''.join(buffer), buffer_start)
                    buffer = []
                idx = self._handle_image_group(idx)
                continue
            try:
                pipe = parse_pipe_table_at(self.lines, idx)
            except ValueError as exc:
                self.diag('error', 'INVALID_PIPE_TABLE', str(exc), idx + 1)
                pipe = None
            if pipe:
                if buffer:
                    self._flush_outside(''.join(buffer), buffer_start)
                    buffer = []
                idx = self._handle_pipe_table(idx, pipe)
                continue
            fence = FENCE_OPEN.match(line) if (lead_spaces <= 3 and lstripped.startswith(('```', '~~~'))) else None
            if fence:
                if buffer:
                    self._flush_outside(''.join(buffer), buffer_start)
                    buffer = []
                idx = self._handle_fence(idx, fence)
                continue
            if not buffer:
                buffer_start = idx + 1
            buffer.append(self.lines[idx])
            idx += 1
        if buffer:
            self._flush_outside(''.join(buffer), buffer_start)

    def _resolve_link_definitions(self) -> None:
        if not self.link_definitions:
            return
        # Resolve forward references across headings, fences and tables. Both
        # the IR diagnostics and import patches use the very same matched uses.
        image_uses: dict[str, list[tuple[int, int]]] = {}
        ordinary_links: set[str] = set()
        current_piece = ''
        current_start = 0

        def use_reference(key: str, is_image: bool, index: int, after_label: int, end: int) -> None:
            if is_image:
                self._record_image_span(self.link_definitions[key][0], current_piece, current_start, index, end)
                if self.image_edits is not None:
                    image_uses.setdefault(key, []).append((current_start + after_label, current_start + end))
            elif self.image_edits is not None:
                ordinary_links.add(key)

        for piece, piece_start, definition_ranges in self.link_pieces:
            current_piece, current_start = piece, piece_start
            masked_context(
                piece,
                link_definitions=self.link_definitions,
                definition_ranges=definition_ranges,
                on_reference=use_reference,
                return_masked=False,
            )
        if self.image_edits is None:
            return
        for key, uses in image_uses.items():
            url, target_start, target_end, title = self.link_definitions[key]
            if key in ordinary_links:
                # Keep ordinary links pointing to their original destination.
                suffix = (' ' + title if title else '') + ')'
                for start, end in uses:
                    self.image_edits.append((start, end, url, '(', suffix))
            else:
                self.image_edits.append((target_start, target_end, url, '', ''))

    def _validate_references_and_assets(self) -> None:
        for ref in self.references:
            ref_loc = {'start': ref['start'], 'end': ref['end'], 'objectId': ref['target']}
            if ref['target'] not in self.ids:
                self.diag('error', 'MISSING_REFERENCE', f'找不到引用对象：{ref["kind"]}:{ref["target"]}', ref['line'], ref_loc)
            elif not ref['target'].startswith(ref['kind'] + '-'):
                self.diag('error', 'WRONG_REFERENCE_KIND', f'交叉引用类型不匹配：{ref["kind"]}:{ref["target"]}', ref['line'], ref_loc)
        if self.assets is None:
            return
        root = Path(self.assets)
        for path, line, location in self.assets_used:
            name = ASSET.fullmatch(path)
            if name is None:
                if SOURCE_ASSET.fullmatch(path) is None:
                    self.diag('error', 'INVALID_ASSET', '附件路径无效：' + path, line, location)
                    continue
                rel = path.removeprefix('assets/')
                missing_msg = '找不到原始图形附件：' + path
            else:
                rel = name[1]
                missing_msg = '找不到附件：' + path
            try:
                present = asset_file(root, rel).is_file()
            except ValueError:
                self.diag('error', 'INVALID_ASSET', '附件路径不允许包含链接：' + path, line, location)
                continue
            if not present:
                self.diag('error', 'MISSING_ASSET', missing_msg, line, location)

    def _finalize(self) -> dict[str, Any]:
        for block in self.blocks:
            block['start'] = self.line_starts[block['line'] - 1]
            block['end'] = block['start'] + self.u16_len(block['source'])
        sequence_counts = {'figure': 0, 'table': 0, 'equation': 0}
        sequence_ids: set[str] = set()
        for block in self.blocks:
            if block['type'] not in ('figure', 'image-group', 'table', 'equation', 'mermaid'):
                continue
            oid = block.get('id')
            kind = 'figure' if block['type'] in ('image-group', 'mermaid') else block['type']
            if oid and oid in sequence_ids:
                block['number'] = None
                continue
            if oid:
                sequence_ids.add(oid)
            if kind in sequence_counts:
                sequence_counts[kind] += 1
                block['number'] = sequence_counts[kind]
        refs_by_target: dict[str, list[dict[str, Any]]] = {}
        for ref in self.references:
            refs_by_target.setdefault(ref['target'], []).append(
                {'kind': ref['kind'], 'start': ref['start'], 'end': ref['end']}
            )
        entries: list[dict[str, Any]] = []
        for block in self.blocks:
            oid = block.get('id')
            if not oid:
                continue
            kind = {'heading': 'section', 'image-group': 'figure'}.get(block['type'], block['type'])
            numbered = bool(block.get('numbered', block['type'] == 'figure'))
            entry: dict[str, Any] = {
                'id': oid,
                'kind': kind,
                'line': block['line'],
                'start': block['start'],
                'end': block['end'],
                'numbered': numbered,
                'number': block.get('number') if numbered else None,
                'sequence': {'figure': 'figure', 'table': 'table', 'equation': 'equation'}.get(kind) if numbered else None,
                'scope': 'document' if numbered else None,
            }
            if kind == 'section':
                entry['level'] = block['level']
            if kind == 'table':
                entry['sourceKind'] = block.get('sourceKind', 'enhanced')
            entry['referencedBy'] = refs_by_target.get(oid, [])
            entries.append(entry)
        snapshot: SourceSnapshot = {
            'text_utf8_sha256': hashlib.sha256(self.markdown.encode('utf-8')).hexdigest(),
            'utf16_length': self.total_utf16,
            'newline_mode': 'preserved',
            'bom_preserved': self.markdown.startswith('\ufeff'),
        }
        return {
            'schema': IR_VERSION,
            'source_format': FORMAT,
            'offset_unit': 'utf16',
            'source_snapshot': snapshot,
            'blocks': self.blocks,
            'objects': {'ids': self.ids, 'entries': entries},
            'references': self.references,
            'assets': sorted(set(item[0] for item in self.assets_used)),
            'list_styles': self.styled_lists,
            'diagnostics': self.diagnostics,
            'ok': not any(d['severity'] == 'error' for d in self.diagnostics),
            'stats': dict(Counter(b['type'] for b in self.blocks)),
        }

    def run(self) -> dict[str, Any]:
        self._scan_blocks()
        self._resolve_link_definitions()
        self._validate_references_and_assets()
        return self._finalize()


_REF_PREFIX_BY_KIND = {'figure': 'fig', 'table': 'tbl', 'equation': 'eq'}


def unreferenced_objects(ir: dict[str, Any]) -> list[dict[str, Any]]:
    """Return uniquely-identified figure/table/equation objects with zero matching body references."""
    entries = ir.get('objects', {}).get('entries', [])
    counts = Counter(e.get('id') for e in entries if e.get('id'))
    result: list[dict[str, Any]] = []
    for entry in entries:
        kind = entry.get('kind')
        prefix = _REF_PREFIX_BY_KIND.get(kind)
        oid = entry.get('id')
        if not prefix or not oid or counts[oid] != 1:
            continue
        refs = entry.get('referencedBy') or []
        if not any(r.get('kind') == prefix for r in refs):
            result.append({
                'id': oid,
                'kind': kind,
                'line': entry['line'],
                'start': entry['start'],
                'end': entry['end'],
                'number': entry.get('number'),
            })
    return result


def analyze(markdown: str, assets: Path | None = None, *, image_edits=None) -> dict[str, Any]:
    return _DocumentAnalyzer(markdown, assets, image_edits=image_edits).run()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description='Validate HTML Report Studio Markdown engineering source')
    p.add_argument('action', choices=['validate', 'ir'])
    p.add_argument('source', type=Path, help='a report.md file or report project directory')
    p.add_argument('--output', type=Path, help='IR JSON output path (not the source project)')
    p.add_argument('--json', action='store_true', help='print validation JSON')
    args = p.parse_args(argv)
    source = args.source / 'report.md' if args.source.is_dir() else args.source
    try:
        raw = source.read_bytes()
        result = analyze(raw.decode('utf-8'), assets=source.parent / 'assets')
        result['source_snapshot'].update({
            'file_sha256': hashlib.sha256(raw).hexdigest(),
            'file_bytes': len(raw),
            'source_path': str(source.resolve()),
            'encoding': 'utf-8',
        })
    except (OSError, UnicodeDecodeError, ContractError) as exc:
        if args.json:
            print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
        else:
            print(f'ERROR: {exc}', file=sys.stderr)
        return 2
    if args.action == 'ir':
        payload = json.dumps(result, ensure_ascii=False, indent=2) + '\n'
        if args.output:
            if args.output.resolve() == source.resolve():
                print('ERROR: output path must not overwrite source report.md', file=sys.stderr)
                return 2
            args.output.write_text(payload, encoding='utf-8')
        else:
            print(payload, end='')
        return 0 if result['ok'] else 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        status = 'OK' if result['ok'] else 'INVALID'
        print(f'{status}: {source.name} ({len(result["blocks"])} blocks, {len(result["objects"]["ids"])} objects, {len(result["diagnostics"])} diagnostics)')
        for item in result['diagnostics']:
            print(f'  [{item["severity"].upper()}] L{item["line"]} {item["code"]}: {item["message"]}')
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
