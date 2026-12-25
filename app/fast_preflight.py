"""Zero-browser fast Python preflight for Agent & CLI workflows (`hrs check --fast`).

Combines authoritative `report_contract.analyze`, `render_profile.output_checks`,
footnote definition/reference parity, unescaped currency (`$100`) warnings, and
actionable Agent remediation hints in milliseconds without Playwright/Chromium.
"""
from __future__ import annotations

from file_io import digest as _sha
from pathlib import Path
import re

from project_workspace import is_link
from reference_context import RAW_HTML_REGIONS, is_escaped as _is_escaped, masked_context
from render_profile import normalize as normalize_profile, output_checks, read as read_profile
from report_contract import analyze, unreferenced_objects

# Match the note key grammar in web/note_syntax.js, including CJK identifiers.
FOOTNOTE_KEY = r'[A-Za-z0-9_\u4e00-\u9fff-]{1,80}'
FOOTNOTE_REF_RE = re.compile(rf'\[\^({FOOTNOTE_KEY})\]')
FOOTNOTE_DEF_RE = re.compile(rf'^ {{0,3}}{FOOTNOTE_REF_RE.pattern}:')
CURRENCY_NUM_RE = re.compile(r'\d[\d,]*(?:\.\d+)?')
FIRST_NUM_RE = re.compile(r'^\d[\d,]*(?:\.\d+)?(?![0-9A-Za-z\\])')
UNESCAPED_PIPE_RE = re.compile(r'(?<!\\)\|')
UNESCAPED_DOLLAR_RE = re.compile(r'(?<!\\)\$')
PROSE_BRIDGE_RE = re.compile(
    r'^\d[\d,]*(?:\.\d+)?(?:\s*(?:k|m|bn|usd)\b)?\s+(?:to|and|or|vs\.?|from|per|at|in|for)\s*$',
    re.I,
)
BARE_CJK_RE = re.compile(r'[\u4e00-\u9fff]')
TEX_TEXT_CMD_RE = re.compile(r'\\(?:text|mathrm|textrm|mbox)\b')
QUOTE_PREFIX_RE = re.compile(r' {0,3}>[ \t]?')
ITEM_PREFIX_RE = re.compile(r' {0,3}(?:[-*+]|\d{1,9}[.)])[ \t]+')
FENCE_LINE_RE = re.compile(r' {0,3}(`{3,}|~{3,})(.*)$')
ENGINEERING_HTML_TAG_RE = re.compile(
    r'<!--[\s\S]*?-->|<(?:/?([A-Za-z][A-Za-z0-9:-]*)(?:\s+(?:[^>"\']|"[^"]*"|\'[^\']*\')*)?\s*/?)>',
    re.I,
)
ABSTRACT_QUOTE_RE = re.compile(r'^ {0,3}>[ \t]*摘要：')
QUOTE_LINE_RE = re.compile(r'^ {0,3}>')
ABSTRACT_COMPLEX_RE = re.compile(r'^ {0,3}>[ \t]*(?:#{1,6}\s|[`~]{3,}|(?:[-*+]|\d+[.)])\s|\|)')
_NON_NEWLINE_RE = re.compile(r'[^\r\n]+')

FIX_HINTS = {
    'INVALID_OBJECT': '检查 JSON 转义（反斜杠需写成 \\\\）与必填字段；可运行 hrs schema figure 或 hrs schema table 获取标准模板。',
    'INVALID_IMAGE_GROUP': '组图需满足 ::: {#fig-xxx layout-ncol=2} 包裹 2–12 张本地图片，末行为单行总题注；运行 hrs schema image-group 查看示例。',
    'INVALID_EQUATION': '<!-- hrs:eq id=eq-xxx --> 下一行必须紧贴 $$（中间无空行）。',
    'MISSING_ASSET': '先调用 hrs asset add <工程目录> <图片路径> 将附件安全考入 assets/，再引用返回的规范路径。',
    'EXTERNAL_IMAGE': '工程插图不允许外部 URL；请先下载并通过 hrs asset add 导入本地 assets/。',
    'MISSING_REFERENCE': '运行 hrs read objects <工程目录> 核对已注册的对象 ID，确保前缀匹配（@fig:/@tbl:/@sec:/@eq:）。',
    'WRONG_REFERENCE_KIND': '引用前缀须与目标对象类型一致（fig- 用 @fig:，tbl- 用 @tbl:，sec- 用 @sec:，eq- 用 @eq:）。',
    'DUPLICATE_ID': '全篇稳定 ID 必须唯一；请修改重复对象的 id 后缀。',
    'MULTIPLE_H1': '工程报告模式仅允许一个顶层 # 主标题（H1），请将其余章节降为 ##（H2）及以下。',
    'HEADING_LEVEL_GAP': '工程报告标题不可跳级（如 H2 直接跳到 H4），请逐级连续使用 # 至 ######。',
    'HEADING_SOURCE_PREFIX': '工程报告自动生成章节号；请去掉标题开头的数字序号，或在确认保留原文编号时显式传入 --accept-numbered-headings。',
    'UNESCAPED_CURRENCY': '表示美元金额时请写为 \\$100，避免与 $...$ 行内数学公式定界符混淆。',
    'DUPLICATE_FOOTNOTE': '同一个 [^key]: 脚注定义只能出现一次；重复引用请直接在正文重复写 [^key]。',
    'UNDEFINED_FOOTNOTE': '正文引用的 [^key] 缺少对应的顶层 [^key]: 说明文字定义。',
    'ENGINEERING_HTML_LITERAL': '工程模式按源码显示非装饰性 HTML 标签；如需结构化表格/插图请改用 HRS 规范对象。',
    'MULTIPLE_ABSTRACTS': '工程报告开头仅允许一个 `> 摘要：...` 摘要块，多余摘要块会降级为普通引用。',
}


def enrich_diagnostics(diagnostics: list[dict]) -> list[dict]:
    """Attach concise Agent remediation hints (`fix_hint`) without mutating core fields."""
    enriched = []
    for item in diagnostics:
        hint = FIX_HINTS.get(item.get('code', ''))
        if hint and 'fix_hint' not in item:
            enriched.append({**item, 'fix_hint': hint})
        else:
            enriched.append(dict(item))
    return enriched


def _tokenize_line_math(line: str, *, is_table: bool = False) -> list[dict]:
    """Line-scoped math/text tokenizer matching web/table_content.js semantics."""
    parts: list[dict] = []
    plain = 0
    i = 0
    n = len(line)
    while i < n:
        if line[i] == '`':
            ticks = 1
            while i + ticks < n and line[i + ticks] == '`':
                ticks += 1
            close = line.find('`' * ticks, i + ticks)
            if close >= 0:
                i = close + ticks
                continue
        opener = closer = ''
        display = False
        if line[i] == '$' and not _is_escaped(line, i):
            display = (i + 1 < n and line[i + 1] == '$')
            opener = closer = ('$$' if display else '$')
        elif line[i:i + 2] == '\\(' and not _is_escaped(line, i):
            opener, closer = '\\(', '\\)'
        elif line[i:i + 2] == '\\[' and not _is_escaped(line, i):
            opener, closer, display = '\\[', '\\]', True
        if not opener:
            i += 1
            continue
        if is_table and opener == '$' and (i + 1 >= n or line[i + 1].isspace()):
            i += 1
            continue
        close = i + len(opener)
        while True:
            close = line.find(closer, close)
            if close < 0:
                break
            if _is_escaped(line, close):
                close += len(closer)
                continue
            if closer == '$' and ((close > 0 and line[close - 1] == '$') or (close + 1 < n and line[close + 1] == '$')):
                close += 1
                continue
            if is_table and closer == '$' and close > 0 and line[close - 1].isspace():
                close += 1
                continue
            break
        if close < 0:
            i += len(opener)
            continue
        tex = line[i + len(opener):close]
        if not tex.strip():
            i += len(opener)
            continue
        if i > plain:
            parts.append({'kind': 'text', 'text': line[plain:i], 'from': plain, 'to': i})
        end = close + len(closer)
        parts.append({'kind': 'math', 'tex': tex, 'display': display, 'raw': line[i:end], 'from': i, 'to': end})
        i = plain = end
    if plain < n:
        parts.append({'kind': 'text', 'text': line[plain:], 'from': plain, 'to': n})
    return parts


def _mask_nested_fences(src: str) -> str:
    """Hide fenced code until its closer or the end of its containing list/quote."""
    lines = src.splitlines(keepends=True)
    def hide(start: int, stop: int) -> None:
        for i in range(start, stop):
            raw = lines[i]
            width = len(raw.rstrip('\r\n'))
            lines[i] = ' ' * width + raw[width:]

    start = 0
    marker = ''
    containers: list[int] = []  # 0 = quote marker, otherwise list continuation indent
    for index, raw in enumerate(lines):
        body = raw.rstrip('\r\n')
        line = body.expandtabs(4)
        offset = 0
        if marker:
            for indent in containers:
                if indent:
                    if line[offset:].strip() and not line.startswith(' ' * indent, offset):
                        break
                    offset += indent
                else:
                    quote = QUOTE_PREFIX_RE.match(line, offset)
                    if not quote:
                        break
                    offset = quote.end()
            else:
                closing = FENCE_LINE_RE.match(line, offset)
                if closing and closing[1].startswith(marker) and not closing[2].strip():
                    hide(start, index + 1)
                    marker = ''
                continue
            # Marked lexes an unterminated fence in a list item as ordinary text.
            if not any(containers):
                hide(start, index)
            marker = ''
        if '```' not in line and '~~~' not in line:
            continue
        offset = 0
        containers = []
        while True:
            quote = QUOTE_PREFIX_RE.match(line, offset)
            item = None if quote else ITEM_PREFIX_RE.match(line, offset)
            if not quote and not item:
                break
            containers.append(0 if quote else item.end() - offset)
            offset = (quote or item).end()
        opening = FENCE_LINE_RE.match(line, offset)
        if opening and not (opening[1][0] == '`' and '`' in opening[2]):
            marker = opening[1]
            start = index
    if marker and not any(containers):
        hide(start, len(lines))
    return ''.join(lines)


def _scan_engineering_extras(ir: dict, profile: str, blocks: list[dict]) -> list[dict]:
    """Match web/render_profile.js ENGINEERING_HTML_LITERAL and MULTIPLE_ABSTRACTS checks."""
    if profile != 'engineering':
        return []
    extras: list[dict] = []
    title = next((b for b in blocks if b.get('type') == 'heading' and b.get('level') == 1), None)
    chapter = next(
        (b for b in blocks if b.get('type') == 'heading' and b.get('level') == 2 and (not title or b['start'] > title['start'])),
        None,
    )
    abstracts = 0
    for block in blocks:
        btype = block.get('type')
        src = block.get('source', '')
        if '<' in src and (btype in ('markdown', 'heading') or block.get('sourceKind') == 'gfm-pipe'):
            visible = masked_context(src, mask_html=False, mask_raw_html=False)
            if any((m[1] or '').lower() not in ('mark', 'span') for m in ENGINEERING_HTML_TAG_RE.finditer(visible)):
                extras.append({
                    'code': 'ENGINEERING_HTML_LITERAL',
                    'severity': 'warning',
                    'line': block['line'],
                    'start': block['start'],
                    'end': block['end'],
                    'message': '工程预览按源码显示 HTML。Word 导出保留无法映射的标签或片段原文。',
                })
        if btype == 'markdown' and block.get('sourceKind') != 'html' and title and block['start'] >= title['end'] and block['start'] < (chapter['start'] if chapter else ir['source_snapshot']['utf16_length']):
            # Count consecutive blockquote paragraphs starting with `> 摘要：`
            in_quote = False
            quote_is_abstract = False
            quote_complex = False
            for raw_line in src.splitlines():
                if QUOTE_LINE_RE.match(raw_line):
                    if not in_quote:
                        in_quote = True
                        quote_is_abstract = bool(ABSTRACT_QUOTE_RE.match(raw_line))
                        quote_complex = False
                    if ABSTRACT_COMPLEX_RE.match(raw_line):
                        quote_complex = True
                else:
                    if in_quote and quote_is_abstract and not quote_complex:
                        abstracts += 1
                    in_quote = False
                    quote_is_abstract = False
                    quote_complex = False
            if in_quote and quote_is_abstract and not quote_complex:
                abstracts += 1
    if abstracts > 1:
        extras.append({
            'code': 'MULTIPLE_ABSTRACTS',
            'severity': 'warning',
            'line': title['line'] if title else 1,
            'message': '开头存在多个摘要块，按普通引用处理。',
        })
    return extras


def _scan_footnotes_and_currency(markdown: str, ir: dict, blocks: list[dict]) -> list[dict]:
    """Scan non-code blocks for footnote parity & unescaped currency `$` warnings."""
    # Structured JSON objects may encode `[^key]` via valid JSON escapes (`\u005b^key]`),
    # so footnote checks cannot short-circuit on literal `'[^' in markdown` alone.
    has_structured_objects = any(
        b.get('type') in ('table', 'figure', 'image-group') and b.get('sourceKind') != 'gfm-pipe'
        for b in blocks
    )
    has_footnotes = ('[^' in markdown) or has_structured_objects
    has_dollars = '$' in markdown
    if not has_footnotes and not has_dollars:
        return []
    extra: list[dict] = []
    has_astral = ir['source_snapshot']['utf16_length'] != len(markdown)

    def u16(s: str) -> int:
        return (len(s.encode('utf-16-le')) >> 1) if has_astral else len(s)

    # 1. Footnote definitions & references outside fenced blocks / math / code / HTML comments
    if has_footnotes:
        defs: dict[str, list[tuple[int, int, int]]] = {}
        refs_found: dict[str, tuple[int, int, int]] = {}
        for block in blocks:
            btype = block.get('type')
            if block.get('sourceKind') == 'html' or btype not in ('markdown', 'heading', 'table', 'figure', 'image-group'):
                continue
            src = block.get('source', '')
            orig_src = block.get('_raw_source', src)
            orig_lines: list[str] | None = None
            base_line = block['line']
            prose = btype in ('markdown', 'heading') or block.get('sourceKind') == 'gfm-pipe'
            if btype == 'markdown' and '[^' in src:
                def_scan_src = (
                    RAW_HTML_REGIONS.sub(lambda m: _NON_NEWLINE_RE.sub(lambda s: ' ' * (s.end() - s.start()), m[0]), src)
                    if '<' in src
                    else src
                )
                orig_lines = orig_src.splitlines(keepends=True)
                line_pos = block['start']
                for offset, raw in enumerate(def_scan_src.splitlines(keepends=True)):
                    orig_raw = orig_lines[offset]
                    lineno = base_line + offset
                    stripped = raw[1:] if lineno == 1 and raw.startswith('\ufeff') else raw
                    trimmed = stripped.rstrip('\r\n')
                    m_def = FOOTNOTE_DEF_RE.match(trimmed)
                    line_width = u16(orig_raw)
                    if m_def:
                        end_trim = 2 if orig_raw.endswith('\r\n') else (1 if orig_raw.endswith('\n') else 0)
                        defs.setdefault(m_def.group(1), []).append((lineno, line_pos, line_pos + line_width - end_trim))
                    line_pos += line_width
            # Check footnote references on masked prose
            if prose:
                texts_to_check = [src] if '[^' in src else []
            else:
                # Match ReportObjectCatalog.sourceTexts. JSON strings need not have
                # a literal spelling in the source, so locate their containing block.
                data = block['data']
                texts_to_check = [data.get('caption', '')]
                texts_to_check.extend(image['caption'] for image in data.get('images', []))
                texts_to_check.extend(cell['text'] for row in data.get('rows', []) for cell in row if cell)
            for chunk in texts_to_check:
                if '[^' not in chunk:
                    continue
                masked_lines = masked_context(chunk, mask_images=True).splitlines(keepends=True)
                raw_lines = chunk.splitlines(keepends=True)
                if prose and orig_lines is None:
                    orig_lines = orig_src.splitlines(keepends=True)
                line_pos = block['start']
                for idx, mline in enumerate(masked_lines):
                    raw_line = raw_lines[idx]
                    orig_line = orig_lines[idx] if prose and orig_lines is not None else raw_line
                    if '[^' in mline:
                        for m_ref in FOOTNOTE_REF_RE.finditer(mline):
                            key = m_ref.group(1)
                            if key in refs_found or _is_escaped(raw_line, m_ref.start()):
                                continue
                            if prose:
                                ln = base_line + idx
                                s = line_pos + u16(orig_line[:m_ref.start()])
                                refs_found[key] = (ln, s, s + u16(m_ref.group(0)))
                            else:
                                refs_found[key] = (base_line, block['start'], block['end'])
                    if prose:
                        line_pos += u16(orig_line)

        for key, def_spans in defs.items():
            if len(def_spans) > 1:
                first_line = def_spans[0][0]
                for dup_line, dup_start, dup_end in def_spans[1:]:
                    extra.append({
                        'code': 'DUPLICATE_FOOTNOTE',
                        'severity': 'error',
                        'line': dup_line,
                        'start': dup_start,
                        'end': dup_end,
                        'message': f'脚注定义重复：[^{key}]（首次定义在第 {first_line} 行）',
                    })
        for key, (ln, s, e) in refs_found.items():
            if key not in defs:
                extra.append({
                    'code': 'UNDEFINED_FOOTNOTE',
                    'severity': 'error',
                    'line': ln,
                    'start': s,
                    'end': e,
                    'message': f'脚注未定义：[^{key}]',
                })

    # 2. Unescaped currency '$' scan matching web/preflight.js
    if has_dollars:
        for block in blocks:
            btype = block.get('type')
            if block.get('sourceKind') == 'html' or (btype not in ('markdown', 'heading') and block.get('sourceKind') != 'gfm-pipe'):
                continue
            src = block.get('source', '')
            if '$' not in src:
                continue
            orig_lines = block.get('_raw_source', src).splitlines(keepends=True)
            is_table = (btype == 'table')
            base_line = block['line']
            line_start = block['start']
            for offset, raw_line in enumerate(src.splitlines(keepends=True)):
                orig_raw = orig_lines[offset]
                line_width = u16(orig_raw)
                if '$' not in raw_line:
                    line_start += line_width
                    continue
                line = raw_line.rstrip('\r\n')
                ln = base_line + offset
                parts = _tokenize_line_math(line, is_table=is_table)
                for part in parts:
                    if part['kind'] == 'text':
                        txt = part['text']
                        txt_len = len(txt)
                        j = 0
                        while j < txt_len:
                            ch = txt[j]
                            if ch == '`':
                                ticks = 1
                                while j + ticks < txt_len and txt[j + ticks] == '`':
                                    ticks += 1
                                close = txt.find('`' * ticks, j + ticks)
                                j = (close + ticks) if close >= 0 else (j + ticks)
                                continue
                            if ch == '<' and txt.startswith('<!--', j):
                                close = txt.find('-->', j + 4)
                                if close >= 0:
                                    j = close + 3
                                    continue
                            if (
                                ch == '$'
                                and not _is_escaped(txt, j)
                                and (j + 1 >= txt_len or txt[j + 1] != '$')
                                and (j == 0 or txt[j - 1] != '$')
                            ):
                                num = CURRENCY_NUM_RE.match(txt, j + 1)
                                if num:
                                    s = line_start + u16(line[:part['from'] + j])
                                    e = s + 1 + len(num.group(0))
                                    extra.append({
                                        'code': 'UNESCAPED_CURRENCY',
                                        'severity': 'warning',
                                        'line': ln,
                                        'start': s,
                                        'end': e,
                                        'message': '疑似未转义的美元金额符号 $；若表示金额请转义为 \\$，以免与公式定界符混淆',
                                    })
                                    j += 1 + len(num.group(0))
                                    continue
                            j += 1
                    elif not part['display'] and part['raw'].startswith('$') and not part['raw'].startswith('$$'):
                        tex = part['tex']
                        first_num = FIRST_NUM_RE.match(tex)
                        if not first_num:
                            continue
                        next_amount = bool(CURRENCY_NUM_RE.match(line, part['to']))
                        has_pipe = (is_table or line.lstrip().startswith('|')) and bool(UNESCAPED_PIPE_RE.search(tex))
                        has_bare_cjk = bool(BARE_CJK_RE.search(tex)) and not bool(TEX_TEXT_CMD_RE.search(tex))
                        has_bridge = next_amount and bool(PROSE_BRIDGE_RE.match(tex))
                        if has_pipe or (next_amount and has_bare_cjk) or has_bridge:
                            stolen = bool(UNESCAPED_DOLLAR_RE.search(line, part['to']))
                            s = line_start + u16(line[:part['from']])
                            e = (s + 1 + len(first_num.group(0))) if stolen else (line_start + u16(line[:part['to']]))
                            extra.append({
                                'code': 'UNESCAPED_CURRENCY',
                                'severity': 'warning',
                                'line': ln,
                                'start': s,
                                'end': e,
                                'message': (
                                    '疑似未转义的美元金额符号 $ 吞并了后续公式定界符；请转义为 \\$'
                                    if stolen
                                    else '疑似两处未转义的美元金额符号 $ 被误配对为行内公式；若表示金额请转义为 \\$'
                                ),
                            })
                line_start += line_width
    return extra


def check_fast(source: Path, *, render_profile: str | None = None,
               accept_numbered_headings: bool = False,
               include_hints: bool = True) -> dict:
    """Check static source and assets. Final readiness is determined by the browser preflight."""
    target = Path(source).resolve()
    if is_link(target):
        raise ValueError('Source path may not be a filesystem link: ' + str(target))
    if target.is_dir():
        project = target
        md_file = project / 'report.md'
        if not md_file.is_file() or is_link(md_file):
            raise ValueError('Choose an HRS project containing report.md: ' + str(project))
        assets_dir = project / 'assets'
        if assets_dir.exists() and (not assets_dir.is_dir() or is_link(assets_dir)):
            raise ValueError('Project assets must be a real directory')
    else:
        md_file = target
        if not md_file.is_file():
            raise ValueError('Markdown file does not exist: ' + str(md_file))
        project = md_file.parent if md_file.name == 'report.md' else None
        assets_dir = (project / 'assets') if project and (project / 'assets').is_dir() else None

    raw = md_file.read_bytes()
    has_bom = raw.startswith(b'\xef\xbb\xbf')
    text = raw.decode('utf-8')
    profile = read_profile(project) if render_profile is None else normalize_profile(render_profile)
    ir = analyze(text, assets=assets_dir if assets_dir is not None else (project / 'assets' if project else None))
    ir['source_snapshot'].update({
        'file_sha256': _sha(raw),
        'file_bytes': len(raw),
        'encoding': 'utf-8-sig' if has_bom else 'utf-8',
        'has_bom': has_bom,
    })

    blocked = {'UNSUPPORTED_OBJECT_FIELDS'} if profile == 'engineering' else set()
    diagnostics = [
        ({**d, 'severity': 'error'} if d['code'] in blocked else dict(d))
        for d in ir['diagnostics']
    ]
    seen = {(d['code'], d.get('start'), d.get('end')) for d in diagnostics}
    # Share one position-preserving view across HTML, footnote and currency checks;
    # keep `_raw_source` so UTF-16 diagnostic offsets never drift when astral chars are masked.
    blocks = [
        {**block, '_raw_source': block['source'], 'source': _mask_nested_fences(block['source'])}
        if block['type'] == 'markdown' and ('```' in block['source'] or '~~~' in block['source']) else block
        for block in ir['blocks']
    ]
    for item in [*output_checks(ir, profile), *_scan_engineering_extras(ir, profile, blocks), *_scan_footnotes_and_currency(text, ir, blocks)]:
        key = (item['code'], item.get('start'), item.get('end'))
        if key not in seen:
            diagnostics.append(item)
            seen.add(key)

    if include_hints:
        diagnostics = enrich_diagnostics(diagnostics)

    valid = not any(d['severity'] == 'error' for d in diagnostics)
    has_prefix = any(d['code'] == 'HEADING_SOURCE_PREFIX' for d in diagnostics)
    passed = valid and (profile != 'engineering' or accept_numbered_headings or not has_prefix)

    return {
        'ok': True,
        'operation': 'check',
        'schema': 'hrs-output-preflight-v1',
        'render_profile': profile,
        'valid': valid,
        'fast_check_passed': passed,
        'safeToCompile': False,
        'word_compile_ready': False,
        'accept_numbered_headings': bool(accept_numbered_headings),
        'diagnostics': diagnostics,
        'unreferenced_objects': unreferenced_objects(ir),
        'stats': ir['stats'],
        'source_snapshot': ir['source_snapshot'],
        'source_unchanged': True,
        'conversion_model_api_calls': 0,
        'preflight': {
            'scope': 'engineering-text' if profile == 'engineering' else 'free-text',
            'complete': False,
            'engine': 'HRS/Python-Fast',
            'browser_verified': False,
            'assets_checked': project is not None or assets_dir is not None,
            'downstream_verified': False,
        },
    }
