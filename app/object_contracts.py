"""Object-level schema validation for engineering tables, figures, and image groups.

Pure Python standard library; shared by report_contract.analyze and offline callers.
"""
from __future__ import annotations

import math
import re
from typing import Any

from asset_paths import normalize_asset

ID = re.compile(r'^[A-Za-z][A-Za-z0-9_-]{0,63}$')
EMF_ASSET = re.compile(r'^assets/([a-f0-9]{16})\.emf$', re.I)
SOURCE_ASSET = re.compile(r'^assets/([a-f0-9]{16})\.(pdf|emf|svg|png|jpe?g|webp)$', re.I)
GROUP_OPEN = re.compile(r'^ {0,3}:::[ \t]+\{([^\r\n]*)\}[ \t]*$')
GROUP_CLOSE = re.compile(r'^ {0,3}:::[ \t]*$')
GROUP_IMAGE = re.compile(r'^!\[((?:\\.|[^\]\\])*)\]\(([^\s()]+)\)(?:\s+\{([^\r\n{}]+)\})?$')


class ContractError(ValueError):
    """Raised when an engineering report object violates its schema contract."""


def check_object_id(value: Any, prefix: str) -> None:
    if (
        not isinstance(value, str)
        or not ID.fullmatch(value)
        or not value.startswith(prefix + '-')
        or len(value) <= len(prefix) + 1
    ):
        raise ContractError('对象 ID 必须符合 ' + prefix + '-… 的稳定标识规则')


def validate_table(obj: Any) -> dict[str, Any]:
    if not isinstance(obj, dict) or obj.get('schema') != 'report-table-v1':
        raise ContractError('应为 report-table-v1 对象')
    check_object_id(obj.get('id'), 'tbl')
    if not isinstance(obj.get('caption'), str) or len(obj['caption']) > 300:
        raise ContractError('表题长度不能超过 300 字')
    rows = obj.get('rows')
    if not isinstance(rows, list) or not (1 <= len(rows) <= 100):
        raise ContractError('表格行数必须为 1–100')
    cols = len(rows[0]) if isinstance(rows[0], list) else 0
    if not (1 <= cols <= 30) or any(not isinstance(r, list) or len(r) != cols for r in rows):
        raise ContractError('表格列数必须为 1–30，且所有行等宽')
    covered: set[tuple[int, int]] = set()
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            if cell is None:
                if (r, c) not in covered:
                    raise ContractError('无主单元格的空占位')
                continue
            if (
                not isinstance(cell, dict)
                or not isinstance(cell.get('text'), str)
                or len(cell['text']) > 30000
            ):
                raise ContractError(f'单元格 {r + 1}:{c + 1} 内容无效')
            rs = cell.get('rowspan')
            cs = cell.get('colspan')
            if (
                type(rs) is not int
                or type(cs) is not int
                or rs < 1
                or cs < 1
                or r + rs > len(rows)
                or c + cs > cols
            ):
                raise ContractError(f'单元格 {r + 1}:{c + 1} 跨度无效')
            for rr in range(r, r + rs):
                for cc in range(c, c + cs):
                    if (rr, cc) in covered:
                        raise ContractError('单元格合并区域重叠')
                    covered.add((rr, cc))
                    if (rr, cc) != (r, c) and rows[rr][cc] is not None:
                        raise ContractError('合并区域其他位置必须是 null')
    result: dict[str, Any] = {
        'schema': obj['schema'],
        'id': obj['id'],
        'caption': obj['caption'],
        'rows': rows,
    }
    if 'columnWidths' in obj:
        widths = obj['columnWidths']
        if (
            not isinstance(widths, list)
            or len(widths) != cols
            or any(
                type(value) not in (int, float)
                or not (0 < value <= 100)
                or not math.isfinite(value)
                for value in widths
            )
            or abs(sum(widths) - 100) > 0.000001
        ):
            raise ContractError('列宽须为与列数相同的正数百分比，合计 100')
        result['columnWidths'] = widths[:]
    if 'align' in obj:
        align = obj['align']
        if (
            not isinstance(align, list)
            or len(align) != cols
            or any(value is not None and value not in ('left', 'right', 'center') for value in align)
        ):
            raise ContractError('表格列对齐信息无效')
        result['align'] = align[:]
    if 'verticalAlign' in obj:
        if obj['verticalAlign'] not in ('top', 'middle', 'bottom'):
            raise ContractError('单元格垂直对齐须为 top / middle / bottom')
        result['verticalAlign'] = obj['verticalAlign']
    # Unknown extension fields are preserved in normalized IR and surfaced as diagnostics.
    known_keys = {'schema', 'id', 'caption', 'rows', 'columnWidths', 'align', 'verticalAlign'}
    extras = {key: value for key, value in obj.items() if key not in known_keys}
    if extras:
        result['extensions'] = extras
    return result


def validate_figure(obj: Any) -> dict[str, Any]:
    if not isinstance(obj, dict) or obj.get('schema') != 'report-figure-v1':
        raise ContractError('应为 report-figure-v1 对象')
    check_object_id(obj.get('id'), 'fig')
    if not isinstance(obj.get('caption'), str) or len(obj['caption']) > 300:
        raise ContractError('图题长度不能超过 300 字')
    kind = obj.get('kind')
    if kind == 'image':
        if not isinstance(obj.get('src'), str) or normalize_asset(obj['src']) != obj['src']:
            raise ContractError('图片路径必须位于本项目 assets/ 下')
        if not isinstance(obj.get('alt', ''), str) or len(obj.get('alt', '')) > 300:
            raise ContractError('图片替代文字无效')
        result: dict[str, Any] = {
            'schema': obj['schema'],
            'id': obj['id'],
            'caption': obj['caption'],
            'kind': 'image',
            'src': obj['src'],
            'alt': obj.get('alt', ''),
        }
        if 'displayWidth' in obj:
            width = obj['displayWidth']
            if type(width) is not int or not 10 <= width <= 100:
                raise ContractError('图宽应为 10 到 100 的整数百分比')
            result['displayWidth'] = width
        vector = obj.get('vectorSource')
        if vector is not None:
            matched = EMF_ASSET.fullmatch(vector)
            allowed_previews = {'assets/' + matched[1].lower() + ext for ext in ('.png', '.svg')} if matched else set()
            if not matched or obj['src'].lower() not in allowed_previews:
                raise ContractError('EMF 源图必须与同名 SVG/PNG 预览关联')
            result['vectorSource'] = vector
        fallback = obj.get('rasterFallback')
        if fallback is not None:
            name = re.fullmatch(r'assets/([a-f0-9]{16})\.svg', obj['src'], re.I)
            if not name or not isinstance(fallback, str) or fallback.lower() != 'assets/' + name[1].lower() + '.png':
                raise ContractError('矢量 SVG 的备用 PNG 必须是同名附件')
            result['rasterFallback'] = fallback
        source = obj.get('sourceAsset')
        if source is not None:
            source_match = SOURCE_ASSET.fullmatch(source) if isinstance(source, str) else None
            preview_match = re.fullmatch(r'assets/([a-f0-9]{16})\.(png|jpe?g|webp|svg)', obj['src'], re.I)
            if not source_match or not preview_match or source_match[1].lower() != preview_match[1].lower():
                raise ContractError('图形原件与预览必须位于 assets/，具有相同的 16 位资源 ID')
            ext = source_match[2].lower()
            visible = preview_match[2].lower()
            if ext == 'pdf' and visible != 'png':
                raise ContractError('PDF 原件必须使用同名 PNG 作为排版预览')
            if ext == 'emf' and visible not in ('png', 'svg'):
                raise ContractError('EMF 原件只能对应同名 PNG/SVG 预览')
            if vector is not None and source.lower() != vector.lower():
                raise ContractError('sourceAsset 与原有 vectorSource 不一致')
            result['sourceAsset'] = source
        rendition = obj.get('rendition')
        if rendition is not None:
            allowed_rendition = {'format', 'dpi', 'page', 'width', 'height', 'engine'}
            if not isinstance(rendition, dict) or set(rendition) - allowed_rendition:
                raise ContractError('图形预览元数据字段无效')
            if rendition.get('format') not in ('png', 'svg', 'webp', 'jpeg'):
                raise ContractError('图形预览格式无效')
            if 'dpi' in rendition and (
                isinstance(rendition['dpi'], bool)
                or not isinstance(rendition['dpi'], (int, float))
                or not math.isfinite(rendition['dpi'])
                or not (0 < rendition['dpi'] <= 600)
            ):
                raise ContractError('图形预览有效 DPI 必须大于 0 且不超过 600；未知时省略')
            if type(rendition.get('page')) is not int or rendition['page'] != 1:
                raise ContractError('图形预览当前仅支持 PDF 第 1 页')
            if rendition['format'] != obj['src'].rsplit('.', 1)[-1].lower().replace('jpg', 'jpeg'):
                raise ContractError('图形预览格式与 src 后缀不一致')
            for field in ('width', 'height'):
                if field in rendition and (type(rendition[field]) is not int or not (1 <= rendition[field] <= 4096)):
                    raise ContractError('图形预览像素尺寸超出限制')
            if 'engine' in rendition and (
                not isinstance(rendition['engine'], str)
                or not re.fullmatch(r'[A-Za-z0-9_-]{1,36}', rendition['engine'])
            ):
                raise ContractError('图形预览渲染引擎名称无效')
            result['rendition'] = dict(rendition)
        known_image_keys = {
            'schema', 'id', 'caption', 'kind', 'src', 'alt',
            'vectorSource', 'rasterFallback', 'sourceAsset', 'rendition', 'displayWidth',
        }
        extras = {key: value for key, value in obj.items() if key not in known_image_keys}
        if extras:
            result['extensions'] = extras
        return result
    if kind == 'mermaid':
        if not isinstance(obj.get('source'), str) or not obj['source'].strip() or len(obj['source']) > 50000:
            raise ContractError('Mermaid 图形源数据无效')
        result = {
            'schema': obj['schema'],
            'id': obj['id'],
            'caption': obj['caption'],
            'kind': 'mermaid',
            'source': obj['source'],
        }
        extras = {key: value for key, value in obj.items() if key not in {'schema', 'id', 'caption', 'kind', 'source'}}
        if extras:
            result['extensions'] = extras
        return result
    raise ContractError('图形 kind 只能为 image 或 mermaid')


def parse_image_group(source: str) -> dict[str, Any]:
    lines = source.replace('\r\n', '\n').replace('\r', '\n').rstrip().split('\n')
    opening = GROUP_OPEN.fullmatch(lines[0])
    if not opening or not GROUP_CLOSE.fullmatch(lines[-1]):
        raise ContractError('组图围栏未闭合或格式错误')
    oid: str | None = None
    columns: int | None = None
    rows: int | None = None
    labels: bool | None = None
    display_width: int | None = None
    for item in opening[1].split():
        if item.startswith('#') and oid is None:
            oid = item[1:]
        elif re.fullmatch(r'layout-ncol=[1-4]', item) and columns is None:
            columns = int(item[-1])
        elif re.fullmatch(r'layout-nrow=[1-3]', item) and rows is None:
            rows = int(item[-1])
        elif re.fullmatch(r'layout-width=(?:[1-9][0-9]|100)', item) and display_width is None:
            display_width = int(item.split('=')[1])
        elif item in ('subfig-labels=on', 'subfig-labels=off') and labels is None:
            labels = item.endswith('on')
        else:
            raise ContractError('组图围栏包含未知或重复属性')
    check_object_id(oid, 'fig')
    if not re.fullmatch(r'fig-[A-Za-z0-9_-]{1,60}', oid or ''):
        raise ContractError('组图 ID 必须为 fig- 开头的稳定标识')
    if columns is None:
        raise ContractError('组图必须指定每行 1–4 列')
    images: list[dict[str, Any]] = []
    caption = ''
    seen_caption = False
    for line in lines[1:-1]:
        if not line.strip():
            continue
        image = GROUP_IMAGE.fullmatch(line)
        if image and not seen_caption:
            if normalize_asset(image[2]) != image[2]:
                raise ContractError('组图图片必须位于本项目 assets/ 下')
            text = re.sub(r'\\([\\\[\]])', r'\1', image[1])
            if len(text) > 300:
                raise ContractError('子图说明最多 300 字')
            item_obj: dict[str, Any] = {'src': image[2], 'caption': text}
            if image[3]:
                props: dict[str, str] = {}
                for chunk in image[3].split():
                    m = re.fullmatch(r'(source|fallback|format|dpi|page|width|height|engine)=([^\s{}]+)', chunk)
                    if not m or m[1] in props:
                        raise ContractError('组图图片元数据包含未知或重复属性')
                    props[m[1]] = m[2]
                if 'source' in props:
                    original = props['source']
                    mat = SOURCE_ASSET.fullmatch(original)
                    if not mat:
                        raise ContractError('组图原始资源路径无效')
                    if mat[2].lower() in ('pdf', 'emf') and image[2].lower() != 'assets/' + mat[1].lower() + '.png':
                        raise ContractError('组图 EMF/PDF 原件必须与 PNG 预览同名')
                    item_obj['sourceAsset'] = original
                if 'fallback' in props:
                    mat = re.fullmatch(r'assets/([a-f0-9]{16})\.svg', image[2], re.I)
                    if not mat or props['fallback'].lower() != 'assets/' + mat[1].lower() + '.png':
                        raise ContractError('组图备用 PNG 必须与 SVG 同名')
                    item_obj['rasterFallback'] = props['fallback']
                rendition: dict[str, Any] = {}
                if 'dpi' in props:
                    if not re.fullmatch(r'[0-9]+(?:\.[0-9]{1,4})?', props['dpi']) or not (0 < float(props['dpi']) <= 600):
                        raise ContractError('组图有效 DPI 无效')
                    rendition['dpi'] = float(props['dpi'])
                for key in ('page', 'width', 'height'):
                    if key in props:
                        if not re.fullmatch(r'[0-9]{1,5}', props[key]) or not (1 <= int(props[key]) <= 20000):
                            raise ContractError('组图预览尺寸/分辨率参数无效')
                        rendition[key] = int(props[key])
                if 'format' in props:
                    if props['format'] not in ('png', 'svg', 'jpeg', 'webp'):
                        raise ContractError('组图预览格式无效')
                    rendition['format'] = props['format']
                if 'engine' in props:
                    if not re.fullmatch(r'[A-Za-z0-9_-]{1,36}', props['engine']):
                        raise ContractError('组图渲染引擎名称无效')
                    rendition['engine'] = props['engine']
                if rendition:
                    item_obj['rendition'] = rendition
            images.append(item_obj)
            continue
        if seen_caption or line.startswith((':::', '![')):
            raise ContractError('组图只允许本地图片行和最后一行组图题')
        if line != line.strip() or len(line) > 300:
            raise ContractError('组图题须为一行文字，最多 300 字，无首尾空白')
        caption = line
        seen_caption = True
    if not (2 <= len(images) <= 12):
        raise ContractError('组图支持 2–12 张图片')
    if len(images) > columns * (rows or 3):
        raise ContractError('组图图片超过行列容量，请增加行数或列数')
    return {
        'schema': 'report-image-group-v1',
        'id': oid,
        'columns': columns,
        **({'rows': rows} if rows is not None else {}),
        **({'displayWidth': display_width} if display_width is not None else {}),
        **({'showSubfigureLabels': labels} if labels is not None else {}),
        'caption': caption,
        'images': images,
    }
