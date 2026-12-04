"""Asset staging, graphics upload decoding, native clipboard intake, and draft imports."""
from __future__ import annotations

import base64
from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
from typing import Any, Callable
import uuid

from asset_paths import asset_file
from asset_validation import (
    ALLOWED_IMAGE,
    LIMIT_IMAGE,
    check_image,
    clean_asset_name,
    normalize_svg,
)
from clipboard_graphics import ClipboardGraphic, emf_to_png, read_windows_graphic, validate_emf
from color_theme import normalize as normalize_color_theme
import document_timestamps as block_times
from export_audit import template_info
from file_io import atomic_write, digest, write_json
from pdf_graphics import png_dimensions, render_pdf_preview, validate_pdf
from project_workspace import is_link
from render_profile import normalize as normalize_profile, normalize_options


def native_clipboard_available() -> bool:
    return os.name == 'nt'


def asset_preflight(
    draft_assets: Path | None,
    asset_paths: list[str],
    project_dir: Path | None,
    *,
    check_image_fn: Callable[..., Any] = check_image,
) -> dict[str, bytes]:
    if draft_assets is None:
        return {}
    prepared: dict[str, bytes] = {}
    for path in asset_paths:
        name = path.removeprefix('assets/')
        clean_asset_name(name)
        current = asset_file(project_dir / 'assets', name) if project_dir else None
        stage = asset_file(draft_assets, name)
        if stage.is_file() and not is_link(stage):
            data = stage.read_bytes()
            check_image_fn(Path(name).suffix.lower(), data)
            if current and current.is_file() and current.read_bytes() != data:
                raise ValueError('附件同名且内容不同：' + name)
            prepared[name] = data
        elif current and current.is_file() and not is_link(current):
            pass
        else:
            raise ValueError('正式保存前找不到图片：assets/' + name)
    return prepared


def retain_draft_assets(
    draft_assets: Path | None,
    current_project: Path | None,
    assets: dict[str, bytes],
    *,
    check_image_fn: Callable[..., Any] = check_image,
) -> dict[str, bytes]:
    """Promote all valid staged draft assets so undo/redo never points to missing bytes."""
    if draft_assets is None or not draft_assets.is_dir():
        return assets
    for path in draft_assets.rglob('*'):
        if is_link(path):
            raise ValueError('暂存附件不能包含链接')
        if path.is_dir():
            continue
        name = clean_asset_name(path.relative_to(draft_assets).as_posix())
        if not path.is_file():
            raise ValueError('暂存附件必须是普通文件')
        data = path.read_bytes()
        check_image_fn(path.suffix.lower(), data)
        existing = asset_file(current_project / 'assets', name) if current_project else None
        if existing and existing.exists() and existing.read_bytes() != data:
            raise ValueError('暂存附件与正式附件冲突：' + name)
        assets[name] = data
    return assets


def store_clipboard_graphic(
    graphic: ClipboardGraphic,
    commit_dir_fn: Callable[[], Path],
    *,
    check_image_fn: Callable[..., Any] = check_image,
) -> dict[str, Any]:
    if not isinstance(graphic, ClipboardGraphic):
        raise ValueError('剪贴板图片格式无效')
    png = graphic.png
    check_image_fn('.png', png)
    if graphic.emf is not None:
        validate_emf(graphic.emf)
    name = uuid.uuid4().hex[:16]
    folder = commit_dir_fn()
    if graphic.emf:
        atomic_write(folder / (name + '.emf'), graphic.emf)
    atomic_write(folder / (name + '.png'), png)
    return {
        'ok': True,
        'path': 'assets/' + name + '.png',
        'vector_source': ('assets/' + name + '.emf') if graphic.emf else None,
        'source_asset': ('assets/' + name + '.emf') if graphic.emf else None,
        'rendition': {'format': 'png', 'dpi': 300, 'page': 1, 'engine': 'win-gdi'} if graphic.emf else None,
        'origin_format': graphic.origin,
        'bytes': len(png),
        'warnings': ['已保存原始 EMF；浏览器采用 300 DPI 有界 PNG 预览，不自动转换为 SVG'] if graphic.emf else [],
    }


def process_upload(
    req: dict[str, Any],
    commit_files_fn: Callable[[list[tuple[str, bytes]]], None],
    commit_dir_fn: Callable[[], Path],
    *,
    check_image_fn: Callable[..., Any] = check_image,
) -> dict[str, Any]:
    name = req.get('name', '')
    if not isinstance(name, str) or not name or '/' in name or '\\' in name or '..' in name or len(name) > 180:
        raise ValueError('图片文件名不合法')
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED_IMAGE and ext not in {'.emf', '.pdf'}:
        raise ValueError('只支持 PNG/JPEG/GIF/WEBP/SVG/EMF/PDF 图形')
    payload = req.get('base64')
    if not isinstance(payload, str) or len(payload) > LIMIT_IMAGE * 2:
        raise ValueError('图片数据无效或过大')
    try:
        data = base64.b64decode(payload, validate=True)
    except Exception as exc:
        raise ValueError('Base64 无效') from exc
    if ext == '.emf':
        validate_emf(data)
        return store_clipboard_graphic(
            ClipboardGraphic(emf_to_png(data), 'Windows EMF 文件', data),
            commit_dir_fn,
            check_image_fn=check_image_fn,
        )
    if ext == '.pdf':
        validate_pdf(data)
        supplied = req.get('preview_base64')
        if supplied is not None:
            if not isinstance(supplied, str) or len(supplied) > LIMIT_IMAGE * 2:
                raise ValueError('PDF 关联 PNG 预览过大')
            try:
                png = base64.b64decode(supplied, validate=True)
            except Exception as exc:
                raise ValueError('PDF 关联 PNG Base64 无效') from exc
            w, h = png_dimensions(png)
            info: dict[str, Any] = {'format': 'png', 'page': 1, 'width': w, 'height': h, 'engine': 'provided'}
            warnings = ['使用同时提供的 PNG 作为 PDF 预览；原始 PDF 未修改']
        else:
            preview = render_pdf_preview(data, dpi=300)
            png = preview.png
            info = {
                'format': 'png',
                'dpi': preview.dpi,
                'page': 1,
                'width': preview.width,
                'height': preview.height,
                'engine': preview.engine,
            }
            warnings = ['PDF 仅预览第 1 页，全部原始页面仍在 PDF 原件内'] if preview.pages > 1 else []
        if len(png) > LIMIT_IMAGE:
            raise ValueError('PDF 预览 PNG 体积过大')
        stem = uuid.uuid4().hex[:16]
        commit_files_fn([(stem + '.pdf', data), (stem + '.png', png)])
        return {
            'ok': True,
            'path': 'assets/' + stem + '.png',
            'source_asset': 'assets/' + stem + '.pdf',
            'rendition': info,
            'bytes': len(png),
            'source_bytes': len(data),
            'warnings': warnings,
        }
    warnings = []
    if ext == '.svg':
        links = req.get('linked_assets', {})
        if not isinstance(links, dict) or len(links) > 32:
            raise ValueError('SVG 附属图片清单无效')
        linked: dict[str, bytes] = {}
        total = 0
        for key, value in links.items():
            if not isinstance(value, str) or len(value) > LIMIT_IMAGE * 2:
                raise ValueError('SVG 附属图片数据无效')
            try:
                raw = base64.b64decode(value, validate=True)
            except Exception as exc:
                raise ValueError('SVG 附属图片 Base64 无效') from exc
            total += len(raw)
            if total > 24 * 1024 * 1024:
                raise ValueError('SVG 附属资源超过 24 MB')
            linked[key] = raw
        data = normalize_svg(data, linked_assets=linked, warnings=warnings)
    check_image_fn(ext, data)
    dest = uuid.uuid4().hex[:16] + ext
    commit_files_fn([(dest, data)])
    return {'ok': True, 'path': 'assets/' + dest, 'bytes': len(data), 'warnings': warnings}


def create_imported_draft(
    req: dict[str, Any],
    did: str,
    folder: Path,
    template: str,
    *,
    check_image_fn: Callable[..., Any] = check_image,
) -> dict[str, Any]:
    text = req.get('markdown')
    assets = req.get('assets', {})
    if not isinstance(text, str) or len(text.encode('utf-8')) > 10 * 1024 * 1024:
        raise ValueError('正文过大')
    if not isinstance(assets, dict) or len(assets) > 100:
        raise ValueError('附件清单无效')
    prepared: dict[str, bytes] = {}
    total = 0
    for raw_name, payload in assets.items():
        name = clean_asset_name(raw_name)
        if not isinstance(payload, str):
            raise ValueError('附件数据无效')
        try:
            blob = base64.b64decode(payload, validate=True)
        except Exception as exc:
            raise ValueError('图片 Base64 无效') from exc
        if Path(name).suffix.lower() == '.svg':
            normalized = normalize_svg(blob)
            if req.get('archive_version') == 'v2' and normalized != blob:
                raise ValueError('v2 归档 SVG 需要安全规范化，但原件不可自动改写：' + name)
            blob = normalized
        check_image_fn(Path(name).suffix.lower(), blob)
        total += len(blob)
        if total > 30 * 1024 * 1024:
            raise ValueError('附件总量过大')
        prepared[name] = blob
    if folder.exists():
        raise ValueError('导入草稿 ID 已存在')
    profile = normalize_profile(req.get('render_profile'))
    info = template_info(template)
    stamps = block_times.reconcile(text, block_times.validate(req.get('block_timestamps')), observed=False)
    base = digest(info['markdown'].encode('utf-8'))
    folder.mkdir()
    (folder / 'assets').mkdir()
    try:
        for name, data in prepared.items():
            atomic_write(folder / 'assets' / name, data)
        write_json(folder / 'state.json', {
            'format': 'html-report-studio-draft-v1',
            'draft_id': did,
            'document_id': 'new',
            'template': template,
            'base_revision': base,
            'render_profile': profile,
            'render_options': normalize_options(req.get('render_options')),
            'color_theme': normalize_color_theme(req.get('color_theme')),
            'block_timestamps': stamps,
            'seq': 1,
            'markdown': text,
            'updated': datetime.now(timezone.utc).isoformat(),
        })
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return {
        'ok': True,
        'draft_id': did,
        'seq': 1,
        'assets_imported': len(prepared),
        'block_timestamps': stamps,
    }


def prepare_imported_assets(
    assets: Any,
    project_dir: Path | None,
    *,
    check_image_fn: Callable[..., Any] = check_image,
) -> dict[str, bytes]:
    prepared: dict[str, bytes] = {}
    total = 0
    for raw_name, payload in assets.items():
        name = clean_asset_name(raw_name)
        if not isinstance(payload, str):
            raise ValueError('附件数据无效')
        try:
            data = base64.b64decode(payload, validate=True)
        except Exception as exc:
            raise ValueError('附件 Base64 无效：' + name) from exc
        if Path(name).suffix.lower() == '.svg':
            data = normalize_svg(data)
        check_image_fn(Path(name).suffix.lower(), data)
        total += len(data)
        if total > 30 * 1024 * 1024:
            raise ValueError('导入附件总量超过 30 MB')
        if project_dir is not None:
            existing = asset_file(project_dir / 'assets', name)
            if existing.is_file() and existing.read_bytes() != data:
                raise ValueError('同名附件内容不同，拒绝覆盖：' + name)
        prepared[name] = data
    return prepared


def read_clipboard_graphic_payload() -> ClipboardGraphic | None:
    return read_windows_graphic()
