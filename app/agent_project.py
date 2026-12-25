"""Agent-friendly project initialization, controlled asset intake, schema templates,
skill export, and unified Word Bridge CLI delegation (no studio server imports).
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from asset_paths import asset_file, normalize_asset
from asset_validation import check_image, clean_asset_name, normalize_svg
from color_theme import NAMES as THEME_NAMES, normalize as normalize_theme
from file_io import digest as _sha, write_json, write_new
from project_workspace import is_link
from render_profile import new_options, normalize as normalize_profile
from report_contract import analyze

APP = Path(__file__).resolve().parent

SCHEMAS = {
    'figure': {
        'description': '单张本地图片对象（图题在下，自动参与全文图序；alt 为可选替代文字，建议填写）',
        'id_rule': 'fig-<1..60 ASCII 字母/数字/_/- >',
        'template': (
            '```report-figure\n'
            '{\n'
            '  "schema": "report-figure-v1",\n'
            '  "id": "fig-example",\n'
            '  "caption": "实验装置与光路示意",\n'
            '  "kind": "image",\n'
            '  "src": "assets/example.png",\n'
            '  "alt": "实验装置与光路示意"\n'
            '}\n'
            '```'
        ),
        'pitfalls': [
            'kind="image" 时 "alt" 可省略（默认为空字符串 ""），若提供须为不超过 300 字的字符串',
            'src 必须使用先存入工程 assets/ 的规范路径（如 assets/foo.png），禁止外部 https:// 链接',
            'displayWidth 可省略，若提供则为 10 到 100 的整数百分比，Word 按模板排版',
            '不要在 caption 中手写“图 1”，编号由 HRS 自动派生',
        ],
    },
    'mermaid': {
        'description': '带稳定引用 ID 与图题的流程图对象（普通无需引用的图也可直接用 ```mermaid 围栏）',
        'id_rule': 'fig-<1..60 ASCII 字母/数字/_/- >',
        'template': (
            '```report-figure\n'
            '{\n'
            '  "schema": "report-figure-v1",\n'
            '  "id": "fig-flow",\n'
            '  "caption": "信号采集与闭环控制流程",\n'
            '  "kind": "mermaid",\n'
            '  "source": "flowchart LR\\n  A[传感器采样] --> B[滤波解算]\\n  B --> C[闭环输出]"\n'
            '}\n'
            '```'
        ),
        'pitfalls': ['JSON 字符串内换行须写为 \\n，反斜杠须写为 \\\\'],
    },
    'image-group': {
        'description': '2–12 张本地图片组成的并排科研组图（共用一个图号，可选子图字母标签）',
        'id_rule': '#fig-<1..60 ASCII 字母/数字/_/- >',
        'template': (
            '::: {#fig-compare layout-ncol=2 subfig-labels=on}\n\n'
            '![工况 A 响应](assets/case_a.png)\n\n'
            '![工况 B 响应](assets/case_b.png)\n\n'
            '不同温控工况下的稳态响应对比\n\n'
            ':::'
        ),
        'pitfalls': [
            'layout-ncol 取值 1..4，可选 layout-nrow=1..3、layout-width=10..100、subfig-labels=on/off',
            '最后一行非空单行文字即为整组总题注（最多 300 字），子图不支持独立 @fig 引用',
        ],
    },
    'table': {
        'description': '支持合并单元格（rowspan/colspan）、列宽比例与垂直对齐的结构化增强表',
        'id_rule': 'tbl-<1..60 ASCII 字母/数字/_/- >',
        'template': (
            '```report-table\n'
            '{\n'
            '  "schema": "report-table-v1",\n'
            '  "id": "tbl-results",\n'
            '  "caption": "各通道关键指标汇总",\n'
            '  "columnWidths": [30, 35, 35],\n'
            '  "align": ["left", "right", "center"],\n'
            '  "verticalAlign": "middle",\n'
            '  "rows": [\n'
            '    [{"text": "联合表头", "rowspan": 1, "colspan": 3}, null, null],\n'
            '    [{"text": "峰值效率", "rowspan": 1, "colspan": 1}, {"text": "$88.4\\\\%$", "rowspan": 1, "colspan": 1}, {"text": "合格", "rowspan": 1, "colspan": 1}]\n'
            '  ]\n'
            '}\n'
            '```'
        ),
        'pitfalls': [
            '被 rowspan/colspan 覆盖的位置必须写 null，每行数组长度必须严格相等',
            'JSON 字符串内的 LaTeX 反斜杠必须双写（例如 "\\\\pm"、"\\\\mathrm{nm}"）',
            'columnWidths 若提供，各项之和必须等于 100',
            '修改已有表格的局部数值、表题或增删数据行时，优先使用 --operation table-patch（{"set_cells":[...],"append_rows":[...],"delete_rows":[...],"caption":"..."}）避免整块重写合并矩阵',
        ],
    },
    'pipe-table': {
        'description': '原生 GFM 管道表（紧贴末行写 : 表题 {#tbl-id} 即可获得表题与交叉引用身份）',
        'id_rule': '可选 {#tbl-<id>}',
        'template': (
            '| 参数 | 实测值 | 指标要求 |\n'
            '| :--- | ---: | :--- |\n'
            '| 线宽 $\\Delta\\lambda$ | 0.35 pm | $\\le 0.50\\,\\mathrm{pm}$ |\n'
            ': 激光器光谱测试结果 {#tbl-spectrum}'
        ),
        'pitfalls': [
            '题注行以冒号加空格 ": " 开头，紧贴表格最后一行（不留两个空行）',
            '单元格内美元金额务必转义为 \\$100，完整 $...$ 公式内的竖线无需额外拆分列',
        ],
    },
    'equation': {
        'description': '可交叉引用的块级公式（禁止手写 \\tag 或正文式号，编号由文档设置统一控制）',
        'id_rule': 'eq-<1..60 ASCII 字母/数字/_/- >',
        'template': (
            '<!-- hrs:eq id=eq-helmholtz -->\n'
            '$$\n'
            '\\nabla^2 \\boldsymbol{E} + k_0^2 n^2 \\boldsymbol{E} = 0\n'
            '$$'
        ),
        'pitfalls': [
            '<!-- hrs:eq id=eq-... --> 与下一行 $$ 之间严禁留空行',
            '不要手写 \\tag{1}，开启 show_equation_numbers 后系统自动排号',
        ],
    },
    'references': {
        'description': '正文交叉引用、章节锚点与脚注语法',
        'template': (
            '## 实验结果与讨论 {#sec-results}\n\n'
            '如 @sec:sec-results 中 @fig:fig-example、@tbl:tbl-results 与 @eq:eq-helmholtz 所示[^calib]。\n\n'
            '[^calib]: 标定基准采用国家计量院溯源波长计。'
        ),
        'pitfalls': [
            '工程模式下只有一个 # 主标题（H1），正文章节从 ##（H2）起连续分级，不手写 "1.1 " 章号前缀',
            '正文中不要在 @fig:xxx 前再重复写“图”（渲染结果自带“图 1”/“表 1”/“式 (1)”）',
            '尽量避免列表嵌套列表：优先用单层列表（1. / 2.），多层结构改用下级标题、分段或表格',
        ],
    },
    'units': {
        'description': '工程物理量、数学变量与美元金额规范',
        'template': '工作波长取 $\\lambda = 248.33\\,\\mathrm{nm}$，温控精度 $\\pm 0.02\\,^\\circ\\mathrm{C}$（或纯文本 532 nm），单件成本 \\$1,200。',
        'pitfalls': [
            '纯数值+单位可直接写正文（如 532 nm）；含变量或等式用行内数学 $\\lambda = 532\\,\\mathrm{nm}$',
            '普通美元金额必须转义为 \\$1,200，防止触发 UNESCAPED_CURRENCY 或吞并后续公式',
        ],
    },
}


def get_schema(kind: str = 'all') -> dict:
    if kind == 'all':
        return {'ok': True, 'schema': 'hrs-agent-schemas-v1', 'kinds': SCHEMAS}
    if kind not in SCHEMAS:
        raise ValueError(f'Unknown schema kind "{kind}"; choose from: all, ' + ', '.join(SCHEMAS))
    return {'ok': True, 'schema': 'hrs-agent-schemas-v1', 'kind': kind, **SCHEMAS[kind]}


def init_project(project_dir: Path, *, title: str = '工程技术报告',
                 profile: str = 'engineering', theme: str = 'blue',
                 show_equation_numbers: bool = False) -> dict:
    """Exclusively initialize a new HRS project directory (`report.md`, `assets/`, `meta.json`)."""
    target = Path(project_dir).resolve()
    if is_link(target) or (target.exists() and is_link(target.parent)):
        raise ValueError('Project directory cannot be a filesystem link: ' + str(target))
    profile = normalize_profile(profile)
    theme = normalize_theme(theme)
    options = new_options(profile)
    if show_equation_numbers:
        options['show_equation_numbers'] = True

    if target.exists():
        if not target.is_dir():
            raise ValueError('Target path exists and is not a directory: ' + str(target))
        if any(target.iterdir()):
            raise ValueError('Target directory is not empty; choose a new folder: ' + str(target))
    else:
        target.mkdir(parents=True, exist_ok=False)

    (target / 'assets').mkdir(exist_ok=True)
    clean_title = title.replace('\r', ' ').replace('\n', ' ').strip() or '工程技术报告'
    if profile == 'engineering':
        initial_md = (
            f'# {clean_title}\n\n'
            '> 摘要：在此填写核心研究背景、方法与关键定量结论。\n\n'
            '## 引言与问题定义 {#sec-intro}\n\n'
            '在此编写正文内容。\n'
        )
    else:
        initial_md = f'# {clean_title}\n\n在此编写笔记内容。\n'

    md_bytes = initial_md.encode('utf-8')
    write_new(target / 'report.md', md_bytes)
    meta = {
        'title': clean_title,
        'render_profile': profile,
        'render_options': options,
        'color_theme': theme,
    }
    write_json(target / 'meta.json', meta)
    return {
        'ok': True,
        'operation': 'init',
        'project': str(target),
        'report': str(target / 'report.md'),
        'assets_dir': str(target / 'assets'),
        'source_sha256': _sha(md_bytes),
        'utf16_length': len(initial_md.encode('utf-16-le')) >> 1,
        'render_profile': profile,
        'render_options': options,
        'color_theme': theme,
    }


def list_assets(project_dir: Path) -> dict:
    project = Path(project_dir).resolve()
    if project.is_file() and project.name == 'report.md':
        project = project.parent
    report_path = project / 'report.md'
    if not report_path.is_file() or is_link(project) or is_link(report_path):
        raise ValueError('Choose a valid HRS project containing report.md: ' + str(project))
    assets_root = project / 'assets'
    ir = analyze(report_path.read_text('utf-8'), assets=assets_root if assets_root.is_dir() else None)
    referenced = set(ir['assets'])
    items = []
    if assets_root.is_dir() and not is_link(assets_root):
        for file in sorted(assets_root.rglob('*')):
            if not file.is_file() or is_link(file):
                continue
            rel = 'assets/' + file.relative_to(assets_root).as_posix()
            raw = file.read_bytes()
            items.append({
                'path': rel,
                'bytes': len(raw),
                'sha256': _sha(raw),
                'referenced': rel in referenced,
            })
    return {
        'ok': True,
        'operation': 'asset-list',
        'project': str(project),
        'count': len(items),
        'assets': items,
    }


def _safe_id_stem(name: str) -> str:
    stem = re.sub(r'[^A-Za-z0-9_-]+', '-', Path(name).stem).strip('-_')
    if not stem or not stem[0].isalnum():
        stem = 'img-' + (stem or '1')
    return stem[:48]


def add_asset(project_dir: Path, input_file: Path, *,
              name: str | None = None,
              figure_id: str | None = None,
              caption: str = '',
              alt: str | None = None) -> dict:
    """Validate and store an image/SVG/PDF/EMF into `project/assets/`, returning a ready snippet."""
    project = Path(project_dir).resolve()
    if project.is_file() and project.name == 'report.md':
        project = project.parent
    report_path = project / 'report.md'
    if not report_path.is_file() or is_link(project) or is_link(report_path):
        raise ValueError('Choose a valid HRS project containing report.md: ' + str(project))
    src_file = Path(input_file).resolve()
    if not src_file.is_file() or is_link(src_file):
        raise ValueError('Input asset must be an existing regular file: ' + str(src_file))

    assets_root = project / 'assets'
    if assets_root.exists() and (not assets_root.is_dir() or is_link(assets_root)):
        raise ValueError('Project assets must be a real directory')
    assets_root.mkdir(exist_ok=True)

    raw = src_file.read_bytes()
    ext = src_file.suffix.lower()
    fig_id = figure_id or ('fig-' + _safe_id_stem(name or src_file.name))
    if not re.fullmatch(r'fig-[A-Za-z0-9_-]{1,60}', fig_id):
        raise ValueError('Invalid --id; must match fig-<1..60 ASCII letters/digits/_/- >')
    alt_text = caption if alt is None else alt

    if ext in ('.pdf', '.emf'):
        digest16 = _sha(raw)[:16]
        orig_rel = f'assets/{digest16}{ext}'
        prev_rel = f'assets/{digest16}.png'
        orig_dest = asset_file(assets_root, f'{digest16}{ext}')
        prev_dest = asset_file(assets_root, f'{digest16}.png')
        rendition = None
        if ext == '.pdf':
            from pdf_graphics import render_pdf_preview, validate_pdf
            validate_pdf(raw)
            preview_info = render_pdf_preview(raw)
            png_bytes = preview_info.png
            rendition = {
                'format': 'png',
                'page': 1,
                'width': preview_info.width,
                'height': preview_info.height,
                **({'dpi': preview_info.dpi} if getattr(preview_info, 'dpi', None) else {}),
            }
        else:
            from clipboard_graphics import emf_to_png, validate_emf
            validate_emf(raw)
            png_bytes = emf_to_png(raw)
        check_image('.png', png_bytes)
        reused = orig_dest.is_file() and prev_dest.is_file() and _sha(orig_dest.read_bytes()) == _sha(raw)
        if not reused:
            if not orig_dest.exists():
                write_new(orig_dest, raw)
            if not prev_dest.exists():
                write_new(prev_dest, png_bytes)
        fig_obj = {
            'schema': 'report-figure-v1',
            'id': fig_id,
            'caption': caption,
            'kind': 'image',
            'src': prev_rel,
            'sourceAsset': orig_rel,
            'alt': alt_text,
            **({'rendition': rendition} if rendition else {}),
        }
        snippet = '```report-figure\n' + json.dumps(fig_obj, ensure_ascii=False, indent=2) + '\n```'
        return {
            'ok': True,
            'operation': 'asset-add',
            'project': str(project),
            'asset_path': prev_rel,
            'source_asset_path': orig_rel,
            'sha256': _sha(png_bytes),
            'source_sha256': _sha(raw),
            'bytes': len(png_bytes),
            'reused_existing': reused,
            'figure_id': fig_id,
            'snippet': snippet,
            'report_modified': False,
        }

    clean_rel = clean_asset_name(name or src_file.name)
    canonical_rel = normalize_asset('assets/' + clean_rel)
    if not canonical_rel:
        raise ValueError('Asset name violates HRS path rules (use ASCII letters/digits/._-): ' + clean_rel)
    if ext == '.svg':
        raw = normalize_svg(raw)
    else:
        check_image(ext, raw)

    dest = asset_file(assets_root, clean_rel)
    reused = False
    if dest.exists():
        if _sha(dest.read_bytes()) == _sha(raw):
            reused = True
        else:
            raise ValueError('ASSET_NAME_CONFLICT: assets/' + clean_rel + ' already exists with different bytes; pass --name')
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        write_new(dest, raw)

    fig_obj = {
        'schema': 'report-figure-v1',
        'id': fig_id,
        'caption': caption,
        'kind': 'image',
        'src': canonical_rel,
        'alt': alt_text,
    }
    snippet = '```report-figure\n' + json.dumps(fig_obj, ensure_ascii=False, indent=2) + '\n```'
    return {
        'ok': True,
        'operation': 'asset-add',
        'project': str(project),
        'asset_path': canonical_rel,
        'sha256': _sha(raw),
        'bytes': len(raw),
        'reused_existing': reused,
        'figure_id': fig_id,
        'snippet': snippet,
        'report_modified': False,
    }


def skill_bundle_root() -> Path:
    return APP / 'agent_skill' / 'hrs-report'


def skill_command(action: str = 'show', target_dir: Path | None = None) -> dict:
    root = skill_bundle_root()
    skill_md = root / 'SKILL.md'
    if not skill_md.is_file():
        raise ValueError('Bundled hrs-report skill is missing from application resources')
    if action == 'path':
        return {'ok': True, 'operation': 'skill-path', 'skill_dir': str(root), 'skill_md': str(skill_md)}
    if action == 'show':
        return {
            'ok': True,
            'operation': 'skill-show',
            'name': 'hrs-report',
            'skill_dir': str(root),
            'content': skill_md.read_text('utf-8'),
            'references': sorted(p.relative_to(root).as_posix() for p in (root / 'references').rglob('*') if p.is_file())
            if (root / 'references').is_dir() else [],
        }
    if action == 'export':
        if target_dir is None:
            raise ValueError('skill export requires --output <skills-root-directory>')
        out_root = Path(target_dir).resolve() / 'hrs-report'
        if out_root.exists():
            raise ValueError('Destination skill folder already exists; remove or choose a new path: ' + str(out_root))
        shutil.copytree(root, out_root)
        written = sorted(p.relative_to(out_root).as_posix() for p in out_root.rglob('*') if p.is_file())
        return {'ok': True, 'operation': 'skill-export', 'output': str(out_root), 'files': written}
    raise ValueError('Unsupported skill action: ' + action)


# Embedded Windows Python has an isolated ._pth and ignores PYTHONPATH.
# Both the dependency probe and the actual Bridge entry use the same sys.path.
_WORD_BOOTSTRAP = (
    "import sys; bridge, libs, app = sys.argv[1:4]; del sys.argv[1:4]; "
    "sys.path[:0] = [p for p in (bridge, libs, app) if p]; "
)


def _word_browser_driver(node, bridge):
    """Check the same module resolution roots used by Bridge/browser_worker.cjs."""
    if not node:
        return False
    script = (
        "const path=require('node:path'); require.resolve('playwright-core', {paths:["
        "process.env.HRS_BRIDGE_NODE_MODULES || process.argv[1], "
        "path.resolve(path.dirname(process.execPath),'../node_modules')]});"
    )
    try:
        return subprocess.run([str(node), '-e', script, str(bridge)], capture_output=True, timeout=10,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def discover_word_bridge(browser_override=None) -> dict:
    from cli import user_data_root
    from host_services import pick_browser
    from word_export import WordExport, runtime_paths

    portable = (APP.parent / 'runtime/python.exe').is_file()
    data_root = APP.parent if portable and not os.environ.get('HRS_DATA_DIR') else user_data_root()
    exporter = WordExport(APP, data_root / 'data/projects')
    explicit = os.environ.get('HRS_WORD_SUPPORT') or os.environ.get('HRS_WORD_BUNDLE')
    rt = None
    error = None
    if explicit:
        try:
            rt = runtime_paths(explicit, APP)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            error = str(exc)
    else:
        rt = exporter.runtime()
        bridge = APP.parent / 'components/hrs-wps-bridge'
        wps = APP.parent / 'template-tool'
        if rt is None and (bridge / 'hrs_bridge/__main__.py').is_file() and (wps / 'config.json').is_file():
            rt = dict(kind='source', python=Path(os.environ.get('HRS_WORD_PYTHON') or sys.executable),
                      bridge=bridge, wps=wps, libs=None, node=None, browser=None, pandoc=None)

    info = dict(available=False, native_available=False, browser_driver_available=False, runtime_kind=None, bridge_root=None, wps_root=None,
                libs=None, python=None, pandoc=None, node=None, browser=None, default_template=None,
                browser_requirements=['Node.js', 'playwright-core', 'Chrome/Chromium/Edge'])
    if rt is None:
        info['error'] = error or 'Select a matching Word component with HRS_WORD_SUPPORT'
        return info
    try:
        config = json.loads((rt['wps'] / 'config.json').read_text('utf-8-sig'))
        template = rt['wps'] / config.get('template', 'templates/target_template.docx')
        pandoc = exporter.pandoc(rt) or shutil.which('pandoc')
        node = os.environ.get('HRS_BRIDGE_NODE') or (rt['node'] if rt['node'] and rt['node'].is_file() else shutil.which('node'))
        browser = browser_override or os.environ.get('CHROMIUM_PATH') or (rt['browser'] if rt['browser'] and rt['browser'].is_file() else None)
        info.update(runtime_kind=rt['kind'], bridge_root=str(rt['bridge']), wps_root=str(rt['wps']),
                    libs=str(rt['libs']) if rt['libs'] else None, python=str(rt['python']),
                    pandoc=str(pandoc) if pandoc else None, node=str(node) if node else None,
                    browser=str(browser) if browser else None,
                    default_template=str(template) if template.is_file() else None)
        probe = subprocess.run(
            [info['python'], '-X', 'utf8', '-B', '-c', _WORD_BOOTSTRAP +
             'from hrs_bridge import __main__; import docx, PIL.Image, lxml.etree',
             info['bridge_root'], info['libs'] or '', str(APP)],
            capture_output=True, encoding='utf8', errors='replace', timeout=15,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if probe.returncode:
            raise ValueError(probe.stderr.strip() or 'Word dependencies could not be loaded')
        info['native_available'] = True
        info['browser'] = str(browser or pick_browser() or '') or None
        info['browser_driver_available'] = _word_browser_driver(node, rt['bridge'])
        info['available'] = bool(info['browser_driver_available'] and info['browser'] and Path(info['browser']).is_file())
        if not info['available']:
            info['error'] = 'Headless Word conversion requires Chrome/Chromium/Edge and Node.js with playwright-core'
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        info['error'] = str(exc)
    return info


def word_main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf8')
    parser = argparse.ArgumentParser(
        prog='hrs word',
        description='Unified Word/DOCX adapter delegating to the matching hrs_bridge component',
    )
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('status', help='Check Word Bridge, WPS template scanner, Python, and Pandoc availability')

    p_to = sub.add_parser('to-docx', help='Compile an HRS project into a native Word .docx')
    p_to.add_argument('source', type=Path)
    p_to.add_argument('--out', type=Path, required=True)
    p_to.add_argument('--template', type=Path, default=None)
    p_to.add_argument('--accept-numbered-headings', action='store_true')
    p_to.add_argument('--notes-mode', choices=('footnotes', 'references'), default='footnotes')
    p_to.add_argument('--strip-body-emphasis', action='store_true')
    p_to.add_argument('--inline-math-mode', choices=('native', 'text'), default='native')
    p_to.add_argument('--browser', type=str, default=None)
    p_to.add_argument('--pandoc', type=str, default=None)

    p_from = sub.add_parser('from-docx', help='Import a Word .docx into a new HRS project directory')
    p_from.add_argument('source', type=Path)
    p_from.add_argument('--out', type=Path, required=True)
    p_from.add_argument('--mode', choices=('editable', 'roundtrip'), default='editable')
    p_from.add_argument('--provenance', type=Path, default=None)
    p_from.add_argument('--structure-map', type=Path, default=None)
    p_from.add_argument('--pandoc', type=str, default=None)
    p_from.add_argument('--browser', type=str, default=None)

    p_an = sub.add_parser('analyze-word', help='Inspect Word structure recognition without writing a project')
    p_an.add_argument('source', type=Path)
    p_an.add_argument('--structure-map', type=Path, default=None)

    args = parser.parse_args(argv)
    info = discover_word_bridge(getattr(args, 'browser', None))
    if args.action == 'status':
        print(json.dumps({'ok': True, 'operation': 'word-status', **info}, ensure_ascii=False))
        return 0
    if not info['native_available'] or (args.action == 'to-docx' and not info['available']):
        print(json.dumps({
            'ok': False,
            'operation': args.action,
            'code': 'WORD_BRIDGE_UNAVAILABLE',
            'error': info.get('error') or 'Matching Word component unavailable',
            'discovered': info,
        }, ensure_ascii=False))
        return 1

    cmd = [
        info['python'], '-X', 'utf8', '-B', '-c', _WORD_BOOTSTRAP +
        'from hrs_bridge.__main__ import main; sys.exit(main())',
        info['bridge_root'], info['libs'] or '', str(APP), '--hrs-root', str(APP),
        '--wps-root', info['wps_root'],
    ]
    pandoc_bin = getattr(args, 'pandoc', None) or info['pandoc']
    if pandoc_bin:
        cmd += ['--pandoc', str(pandoc_bin)]
    if info['node']:
        cmd += ['--node', info['node']]
    browser_bin = getattr(args, 'browser', None) or info['browser']
    if browser_bin:
        cmd += ['--browser', str(browser_bin)]

    cmd.append(args.action)
    cmd.append(str(args.source.resolve()))
    if args.action in ('to-docx', 'from-docx'):
        cmd += ['--out', str(args.out.resolve())]
    if args.action == 'to-docx':
        tpl = args.template or (Path(info['default_template']) if info['default_template'] else None)
        if tpl:
            cmd += ['--template', str(Path(tpl).resolve())]
        if args.accept_numbered_headings:
            cmd.append('--accept-numbered-headings')
        cmd += ['--notes-mode', args.notes_mode, '--inline-math-mode', args.inline_math_mode]
        if args.strip_body_emphasis:
            cmd.append('--strip-body-emphasis')
    elif args.action == 'from-docx':
        cmd += ['--mode', args.mode]
        if args.provenance:
            cmd += ['--provenance', str(args.provenance.resolve())]
        if args.structure_map:
            cmd += ['--structure-map', str(args.structure_map.resolve())]
    elif args.action == 'analyze-word' and args.structure_map:
        cmd += ['--structure-map', str(args.structure_map.resolve())]

    completed = subprocess.run(cmd, capture_output=True, encoding='utf8', errors='replace',
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    out = completed.stdout.strip()
    if out:
        print(out)
    else:
        print(json.dumps({
            'ok': completed.returncode == 0,
            'operation': args.action,
            'error': completed.stderr.strip() or f'hrs_bridge exited with code {completed.returncode}',
        }, ensure_ascii=False))
    return completed.returncode


def init_main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf8')
    parser = argparse.ArgumentParser(prog='hrs init', description='Initialize a new HRS project folder')
    parser.add_argument('project', type=Path, help='New empty directory to initialize')
    parser.add_argument('--title', default='工程技术报告')
    parser.add_argument('--profile', choices=('engineering', 'free'), default='engineering')
    parser.add_argument('--theme', choices=THEME_NAMES, default='blue')
    parser.add_argument('--equation-numbers', action='store_true', help='Enable display equation numbering')
    args = parser.parse_args(argv)
    res = init_project(
        args.project,
        title=args.title,
        profile=args.profile,
        theme=args.theme,
        show_equation_numbers=args.equation_numbers,
    )
    print(json.dumps(res, ensure_ascii=False))
    return 0


def asset_main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf8')
    parser = argparse.ArgumentParser(prog='hrs asset', description='Inspect or safely ingest HRS project assets')
    sub = parser.add_subparsers(dest='action', required=True)
    p_list = sub.add_parser('list', help='List assets in project/assets/ and their reference status')
    p_list.add_argument('project', type=Path)

    p_add = sub.add_parser('add', help='Validate and copy an image/SVG/PDF/EMF into project/assets/')
    p_add.add_argument('project', type=Path)
    p_add.add_argument('file', type=Path)
    p_add.add_argument('--name', default=None, help='Optional clean filename inside assets/')
    p_add.add_argument('--id', dest='figure_id', default=None, help='Optional stable fig-... identifier')
    p_add.add_argument('--caption', default='', help='Figure caption for generated snippet')
    p_add.add_argument('--alt', default=None, help='Alt text (defaults to caption)')

    args = parser.parse_args(argv)
    if args.action == 'list':
        res = list_assets(args.project)
    else:
        res = add_asset(
            args.project, args.file,
            name=args.name, figure_id=args.figure_id, caption=args.caption, alt=args.alt,
        )
    print(json.dumps(res, ensure_ascii=False))
    return 0


def schema_main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf8')
    parser = argparse.ArgumentParser(prog='hrs schema', description='Print canonical HRS object templates & rules')
    parser.add_argument('kind', nargs='?', default='all', choices=('all', *SCHEMAS.keys()))
    args = parser.parse_args(argv)
    print(json.dumps(get_schema(args.kind), ensure_ascii=False, indent=2))
    return 0


def skill_main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf8')
    parser = argparse.ArgumentParser(prog='hrs skill', description='Show or export the bundled hrs-report Agent Skill')
    parser.add_argument('action', nargs='?', default='show', choices=('show', 'path', 'export'))
    parser.add_argument('--output', type=Path, default=None, help='Target skills parent folder for export')
    args = parser.parse_args(argv)
    print(json.dumps(skill_command(args.action, args.output), ensure_ascii=False, indent=2))
    return 0
