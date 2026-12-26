"""Offline HTML delivery security audit, headless PDF renderer, and starter templates."""
from __future__ import annotations

import base64
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from typing import Callable

from file_io import digest
from host_services import pick_browser
from pdf_graphics import validate_pdf

WEB = Path(__file__).resolve().parent / 'web'
SVG_DOCUMENT_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox"
_CSS_COMMENT = re.compile(r'/\*[\s\S]*?(?:\*/|$)')
_CSS_ESCAPE = re.compile(r'\\(?:([0-9a-fA-F]{1,6})[ \t\r\n\f]?|([^\r\n\f]))')
_CSS_CONTROL = re.compile(r'[\x00-\x1f\x7f]')
EXTERNAL_CSS = re.compile(
    r'@import\b|expression\s*\(|url\s*\(\s*(?!["\']?\s*(?:#|data:image/(?:png|jpeg|gif|webp|svg\+xml);base64,))',
    re.I,
)
_FORBIDDEN_URL_ATTRS = frozenset({
    'srcset', 'poster', 'ping', 'background', 'formaction', 'action',
    'manifest', 'codebase', 'dynsrc', 'lowsrc',
})


def _decode_css_escape(match: re.Match[str]) -> str:
    hex_part = match.group(1)
    if hex_part is not None:
        code = int(hex_part, 16)
        if code == 0 or code > 0x10FFFF or 0xD800 <= code <= 0xDFFF:
            return '\ufffd'
        return chr(code)
    return match.group(2)


def normalize_css_for_audit(css: str) -> str:
    """Strip CSS comments, decode backslash escapes, and remove control chars."""
    uncommented = _CSS_COMMENT.sub('', css)
    unescaped = _CSS_ESCAPE.sub(_decode_css_escape, uncommented)
    return _CSS_CONTROL.sub('', unescaped)


def css_has_external(css: str) -> bool:
    return bool(EXTERNAL_CSS.search(normalize_css_for_audit(css)))

TEMPLATES: dict[str, dict[str, str]] = {
    'engineering': {
        'label': '工程技术报告',
        'description': '摘要、技术方案、分析、结论，清爽蓝色样式',
        'theme': 'engineering',
        'markdown': '''# 未命名技术报告

**项目：** 待填写　　**日期：** 待填写

> 摘要：在这里填写摘要。不需要摘要时，删除本段。

## 背景与目标

在这里编写正文。

## 技术方案

### 方法与步骤

填写实验过程、算法或设计说明。

### 参数与公式

在这里插入公式、表格或流程图。

## 结果与讨论

写入数据、分析与图表。

## 结论

填写主要结论与下一步工作。
''',
    },
    'academic': {
        'label': '论文与研究笔记',
        'description': '研究背景、方法、实验、讨论，偏纸质排版',
        'theme': 'academic',
        'markdown': '''# 研究报告标题

**作者：** 待填写　　**日期：** 待填写

## 摘要

简要介绍研究问题与主要贡献。

**关键词：** 关键词一；关键词二

## 引言

介绍研究背景、目标及相关工作。

## 方法

### 原理

介绍关键方法及公式。

### 实验设置

列出数据和实验步骤。

## 结果

插入图表，讨论实验结果。

## 讨论

分析限制和可能的改进。

## 结论

总结研究成果。

## 参考资料

- 资料一
''',
    },
    'brief': {
        'label': '项目说明 / 会议纪要',
        'description': '简洁紧凑，适合方案、记录与快速分享',
        'theme': 'brief',
        'markdown': '''# 项目说明

**主题：** 待填写　　**日期：** 待填写

## 背景

概述本次事项。

## 关键要点

- 要点一
- 要点二

## 方案与安排

| 事项 | 负责人 | 时间 |
| --- | --- | --- |
| 待填写 | 待填写 | 待填写 |

## 决定与后续

- [ ] 待办事项
''',
    },
    'blank': {
        'label': '空白文档',
        'description': '只有标题，保留预设的 6 级标题等样式',
        'theme': 'engineering',
        'markdown': '# 新文档\n\n从这里开始写。\n',
    },
}


class HtmlAudit(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.errors: list[str] = []
        self.reader_scripts = 0
        self.reader_script_bodies: list[str] = []
        self.pdf_blocks: list[str] = []
        self.style_blocks: list[str] = []
        self.has_report_source = False
        self.in_reader_script = False
        self.in_pdf = False
        self.in_style = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): v for k, v in attrs}
        has_dup_attr = len(attr_map) != len(attrs)
        if attr_map.get('id') == 'report-source':
            self.has_report_source = True
        if tag == 'style':
            self.style_blocks.append('')
            self.in_style = True
        if tag in {'iframe', 'object', 'embed', 'link', 'form', 'base', 'meta'}:
            is_allowed_meta = tag == 'meta' and not has_dup_attr and (
                (len(attrs) == 1 and (attr_map.get('charset') or '').lower() == 'utf-8')
                or (
                    len(attrs) == 2
                    and set(attr_map) == {'name', 'content'}
                    and (attr_map.get('name') or '').lower() == 'viewport'
                    and (attr_map.get('content') or '') == 'width=device-width,initial-scale=1'
                )
                or (
                    len(attrs) == 2
                    and set(attr_map) == {'name', 'content'}
                    and (attr_map.get('name') or '').lower() == 'hrs-render-profile'
                    and (attr_map.get('content') or '') in ('free', 'engineering')
                )
            )
            if not is_allowed_meta:
                self.errors.append('禁止的 HTML 元素：' + tag)
        if tag == 'script':
            first_party_reader = (
                not has_dup_attr
                and attr_map.get('id') == 'hrs-reader-runtime'
                and len(attrs) == 1
            )
            is_json_payload = (
                not has_dup_attr
                and attr_map.get('id') in {'report-source', 'hrs-pdf-originals'}
                and attr_map.get('type') == 'application/json'
                and len(attrs) == 2
            )
            if first_party_reader:
                self.reader_scripts += 1
                self.reader_script_bodies.append('')
                self.in_reader_script = True
            elif is_json_payload:
                if attr_map.get('id') == 'hrs-pdf-originals':
                    self.pdf_blocks.append('')
                    self.in_pdf = True
            else:
                self.errors.append('可执行 JavaScript 不允许出现在交付 HTML')
        for key_raw, value_raw in attrs:
            key = key_raw.lower()
            value = value_raw or ''
            if key == 'style' and css_has_external(value):
                self.errors.append('CSS 引用了外部文件')
            if key.startswith('on'):
                self.errors.append('事件处理属性不允许')
            if key in _FORBIDDEN_URL_ATTRS and value.strip():
                self.errors.append(f'有外部文件依赖：{tag}.{key}')
            if key in {'src', 'href', 'xlink:href'}:
                compact = re.sub(r'[\x00-\x20\x7f]+', '', value)
                if tag == 'a' and key == 'href':
                    if re.match(r'(?:javascript|vbscript|data):', compact, re.I):
                        self.errors.append('链接协议不安全')
                    elif re.match(r'file:', compact, re.I) or compact.startswith(('\\\\', '//')):
                        from local_links import path_text
                        try:
                            path_text(value.strip())
                        except ValueError:
                            self.errors.append('文件链接路径无效')
                elif tag in {'use', 'a'} and value.startswith('#'):
                    pass
                elif tag == 'img' and key == 'src' and re.match(
                    r'^data:image/(png|jpeg|gif|webp|svg\+xml);base64,',
                    value,
                ):
                    pass
                else:
                    self.errors.append(f'有外部文件依赖：{tag}.{key}')

    def handle_data(self, data: str) -> None:
        if self.in_reader_script:
            self.reader_script_bodies[-1] += data
        if self.in_pdf:
            self.pdf_blocks[-1] += data
        if self.in_style:
            self.style_blocks[-1] += data

    def handle_endtag(self, tag: str) -> None:
        if tag == 'script':
            self.in_pdf = False
            self.in_reader_script = False
        if tag == 'style':
            self.in_style = False


def audit_export(
    html_document: str,
    *,
    legacy_reader_sha256: set[str] | frozenset[str] = frozenset(),
    web_root: Path = WEB,
) -> None:
    if not html_document.lstrip().lower().startswith('<!doctype html>'):
        raise ValueError('交付文档缺少 HTML doctype')
    parser = HtmlAudit()
    parser.feed(html_document)
    parser.close()
    if parser.in_reader_script or parser.in_pdf or parser.in_style:
        parser.errors.append('交付 HTML 存在未闭合的 script 或 style 标签')
    for css_block in parser.style_blocks:
        if css_has_external(css_block):
            parser.errors.append('CSS 引用了外部文件')
            break
    if parser.reader_scripts:
        canonical = (web_root / 'report_reader.js').read_bytes().decode('utf-8')
        reader_matches = (
            parser.reader_scripts == 1
            and len(parser.reader_script_bodies) == 1
            and (
                parser.reader_script_bodies[0] == canonical
                or digest(parser.reader_script_bodies[0].encode('utf-8')) in legacy_reader_sha256
            )
        )
        if not reader_matches:
            parser.errors.append('交互阅读模块不符合当前软件的完整性校验，拒绝加载未知脚本')
    pdf_blocks = parser.pdf_blocks
    if len(pdf_blocks) > 1:
        raise ValueError('PDF 附件数据块重复')
    if pdf_blocks:
        entries = json.loads(pdf_blocks[0])
        total = 0
        if not isinstance(entries, dict) or len(entries) > 100:
            raise ValueError('PDF 附件清单无效')
        for name, item in entries.items():
            if (
                not re.fullmatch(r'[a-f0-9]{16}\.pdf', name, re.I)
                or not isinstance(item, dict)
                or set(item) != {'base64', 'bytes', 'sha256'}
            ):
                raise ValueError('PDF 附件字段无效')
            encoded = item['base64']
            if not isinstance(encoded, str) or len(encoded) > 16 * 1024 * 1024:
                raise ValueError('PDF 附件超限')
            try:
                raw = base64.b64decode(encoded, validate=True)
            except ValueError as exc:
                raise ValueError('PDF 附件编码无效') from exc
            validate_pdf(raw)
            total += len(raw)
            if (
                total > 30 * 1024 * 1024
                or type(item['bytes']) is not int
                or len(raw) != item['bytes']
                or digest(raw) != item['sha256']
            ):
                raise ValueError('PDF 附件大小或摘要不符')
    if parser.errors:
        raise ValueError('; '.join(parser.errors[:5]))
    if not parser.has_report_source:
        raise ValueError('缺少可再次编辑的源数据')


def render_pdf(
    html_file: Path,
    pdf_file: Path,
    *,
    browser_finder: Callable[[], str | None] = pick_browser,
) -> None:
    """Print a fully self-contained HTML using installed Chromium/Edge, offline."""
    from host_services import render_desktop_pdf
    if render_desktop_pdf(html_file, pdf_file):
        return
    browser = browser_finder()
    if not browser:
        raise RuntimeError('找不到 Edge/Chrome/Chromium，请使用浏览器的“打印→另存为 PDF”')
    with tempfile.TemporaryDirectory(prefix='report_studio_pdf_') as profile:
        args = [
            browser,
            '--headless=new',
            # Keep this one-shot print process deterministic (CfT 152 can
            # hang before navigation with its field trial config enabled).
            '--disable-field-trial-config',
            '--disable-gpu',
            '--no-first-run',
            '--no-default-browser-check',
            '--disable-background-networking',
            '--disable-extensions',
            '--disable-sync',
            '--no-pdf-header-footer',
            '--user-data-dir=' + profile,
            '--print-to-pdf=' + str(pdf_file),
            html_file.resolve().as_uri(),
        ]
        if os.name != 'nt' and hasattr(os, 'geteuid') and os.geteuid() == 0:
            args.insert(1, '--no-sandbox')
        try:
            result = subprocess.run(
                args,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError('本机浏览器 PDF 导出超时；请改用“打印→另存为 PDF”') from exc
        if result.returncode != 0 or not pdf_file.is_file() or pdf_file.stat().st_size < 100:
            raise RuntimeError('浏览器生成 PDF 失败；可以使用“打印→另存为 PDF”备用方式')
        if not pdf_file.read_bytes().startswith(b'%PDF-'):
            raise RuntimeError('浏览器未生成有效的 PDF 文件')


def template_info(template_id: str) -> dict[str, str]:
    if template_id not in TEMPLATES:
        raise ValueError('未知的新建模板')
    return TEMPLATES[template_id]


def document_title(text: str) -> str:
    match = re.search(r'^#\s+(.+?)\s*$', text, re.M)
    return (match.group(1).strip() if match else '未命名报告')[:90]
