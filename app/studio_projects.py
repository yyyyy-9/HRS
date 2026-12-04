"""Project selection/migration, reading packs, local/Word imports, and asset housekeeping."""
from __future__ import annotations

import base64
from pathlib import Path
from typing import Any, Callable
import uuid
import zipfile

from asset_validation import ALLOWED_IMAGE, check_image, normalize_svg
from color_theme import normalize as normalize_color_theme
from file_io import digest
from pdf_graphics import validate_pdf
from project_workspace import (
    _trusted_project_directory,
    copy_project_tree,
    is_link,
)
from reading_pack import (
    MAX_IMAGE as READER_MAX_IMAGE,
    MAX_PDF as READER_MAX_PDF,
    MAX_ZIP_BYTES,
    MIME as READER_MIME,
    ReadBundle,
)
from render_profile import normalize as normalize_profile, normalize_options
from studio_domain import StudioRequestAdapter


def import_local_file(
    adapter: StudioRequestAdapter,
    req: dict[str, Any],
    *,
    pick_import_fn: Callable[..., Any],
    check_image_fn: Callable[..., Any] = check_image,
) -> None:
    if not adapter.authorize('picker'):
        return adapter.send_error_json('请通过编辑器的导入按钮选择文稿', 403)
    if req:
        raise ValueError('导入路径只能来自本机文件选择窗口')
    try:
        source = pick_import_fn()
    except NotImplementedError as exc:
        return adapter.send_error_json(str(exc), 501)
    if source is None:
        return adapter.send_json({'ok': True, 'cancelled': True})
    source_path = Path(source)
    if is_link(source_path) or not source_path.is_file():
        raise ValueError('所选文稿不是普通文件')
    suffix = source_path.suffix.lower()
    if suffix in ('.md', '.markdown'):
        from markdown_import import prepare_markdown_import
        result = prepare_markdown_import(source_path, check_image_fn)
    elif suffix in ('.html', '.htm'):
        if source_path.stat().st_size > 36 * 1024 * 1024:
            raise ValueError('HTML 超过 36 MiB')
        result = {
            'kind': 'html',
            'filename': source_path.name,
            'source': source_path.read_bytes().decode('utf-8-sig'),
        }
    else:
        raise ValueError('只接受 Markdown 或可回编 HTML')
    return adapter.send_json({'ok': True, **result})


def handle_markdown_file_action(adapter: StudioRequestAdapter, action: str, req: dict[str, Any]) -> None:
    if not adapter.authorize('picker'):
        return adapter.send_error_json('仅接受编辑器显式选择或转换 Markdown 文件', 403)
    domain = adapter.domain
    if action == 'check':
        from markdown_file import needs_project
        return adapter.send_json({'ok': True, 'needs_project': needs_project(req.get('markdown'))})
    if action == 'open':
        if req:
            raise ValueError('Markdown 路径只能来自本机文件选择窗口')
        from native_picker import choose
        source = choose(
            purpose='markdown-edit',
            title='直接编辑 Markdown（保存会更新原文件）',
            filters=[('Markdown', '*.md;*.markdown')],
        )
        if source is None:
            return adapter.send_json({'ok': True, 'cancelled': True})
        with domain.server.lock:
            doc_id = domain.server.markdown_files.register(source)
        return adapter.send_json({'ok': True, 'document_id': doc_id})
    if action != 'to-project':
        raise ValueError('Markdown 文件操作不存在')
    with domain.server.lock:
        doc_id = domain.doc_id(req)
        if not domain.has_markdown_file(doc_id):
            raise ValueError('当前不是直接编辑的 Markdown 文件')
        _, original, template, theme = domain.context(doc_id)
        domain.verify_revision(req, original)
        from markdown_file import require_text_only
        text = req.get('markdown')
        require_text_only(text)
        draft_id = domain.draft_id(req)
        domain.verify_draft_owner(draft_id, doc_id)
        target = domain.server.registry.consume_selection(req.get('selection_token'), 'create', 'new')

        def verify_unchanged() -> None:
            if domain.server.source_path(doc_id).read_bytes() != original:
                raise RuntimeError('Markdown 来源已变化，工程转换已取消')

        final, new_id = domain.create_with_assets(
            text,
            template,
            theme,
            {},
            target,
            meta_extra={
                'render_profile': normalize_profile(req.get('render_profile', 'free')),
                'block_timestamps': domain.timestamp_request(req, text),
                'render_options': normalize_options(req.get('render_options')),
                'color_theme': normalize_color_theme(req.get('color_theme')),
            },
            before_commit=verify_unchanged,
        )
        domain.clear_draft(draft_id)
    return adapter.send_json({'ok': True, 'document_id': new_id, 'project_path': str(final)})


def handle_word_import_action(
    adapter: StudioRequestAdapter,
    action: str,
    req: dict[str, Any],
    *,
    pick_import_fn: Callable[..., Any],
) -> None:
    if not adapter.authorize('picker'):
        return adapter.send_error_json('请通过当前编辑器的 Word 导入入口操作', 403)
    domain = adapter.domain
    importer = domain.server.word_import
    allowed = {
        'start': set(),
        'step': {'job_token', 'seq', 'result'},
        'cancel': {'job_token'},
        'finish': {'job_token', 'selection_token'},
    }
    if action not in allowed or set(req) - allowed[action]:
        raise ValueError('Word 导入请求无效；路径只能来自本机选择窗口')
    if action == 'start':
        try:
            source = pick_import_fn(word_document=True)
        except NotImplementedError as exc:
            return adapter.send_error_json(str(exc), 501)
        if source is None:
            return adapter.send_json({'ok': True, 'cancelled': True})
        return adapter.send_json({'ok': True, **importer.begin(source)})
    token = req.get('job_token')
    if action == 'cancel':
        importer.cancel(token)
        return adapter.send_json({'ok': True})
    if action == 'step':
        return adapter.send_json({'ok': True, **importer.step(token, req.get('seq'), req.get('result'))})
    with domain.server.lock:
        target = domain.server.registry.consume_selection(req.get('selection_token'), 'create', 'new')

        def register(path: Path) -> str:
            doc_id = uuid.uuid4().hex
            domain.server.registry.register(doc_id, path)
            return doc_id

        result = importer.commit(token, target, register)
    return adapter.send_json({'ok': True, **result})


def readpack_open_zip(adapter: StudioRequestAdapter, req: dict[str, Any]) -> None:
    if not adapter.authorize('reader'):
        return adapter.send_error_json('阅读包必须在编辑器内主动选择', 403)
    encoded = req.get('base64')
    if not isinstance(encoded, str) or len(encoded) > MAX_ZIP_BYTES * 2:
        raise ValueError('阅读包 ZIP 大小无效或超过 24 MiB')
    try:
        payload = base64.b64decode(encoded, validate=True)
    except Exception as exc:
        raise ValueError('阅读包 ZIP Base64 无效') from exc
    if len(payload) > MAX_ZIP_BYTES:
        raise ValueError('阅读包 ZIP 超过 24 MiB')
    try:
        bundle = ReadBundle(source='zip', archive=payload)
    except zipfile.BadZipFile as exc:
        raise ValueError('阅读包不是有效 ZIP 文件') from exc
    return adapter.send_json(adapter.domain.server.readpacks.register(bundle))


def readpack_close(adapter: StudioRequestAdapter, req: dict[str, Any]) -> None:
    if not adapter.authorize('reader'):
        return adapter.send_error_json('只能通过当前编辑器关闭阅读包', 403)
    adapter.domain.server.readpacks.close(req.get('reader_id'))
    return adapter.send_json({'ok': True})


def readpack_open_folder(
    adapter: StudioRequestAdapter,
    *,
    pick_parent_fn: Callable[..., Any],
) -> None:
    if not adapter.authorize('reader'):
        return adapter.send_error_json('阅读包必须在编辑器内主动选择', 403)
    directory = pick_parent_fn(reading_pack=True)
    if directory is None:
        return adapter.send_error_json('已取消选择阅读包文件夹', 409)
    bundle = ReadBundle(source='folder', root=directory)
    return adapter.send_json(adapter.domain.server.readpacks.register(bundle))


def readpack_document(adapter: StudioRequestAdapter) -> None:
    params = adapter.query_params()
    rid = params.get('reader_id', [''])[0]
    bundle = adapter.domain.server.readpacks.get(rid)
    path = params.get('path', [bundle.main])[0]
    item = bundle.document(path)
    return adapter.send_json({'ok': True, **item})


def readpack_file(
    adapter: StudioRequestAdapter,
    *,
    check_image_fn: Callable[..., Any] = check_image,
) -> None:
    params = adapter.query_params()
    rid = params.get('reader_id', [''])[0]
    bundle = adapter.domain.server.readpacks.get(rid)
    path = params.get('path', [''])[0]
    data = bundle.read(path)
    extension = Path(path).suffix.lower()
    if extension == '.svg':
        data = normalize_svg(data)
    if extension in ALLOWED_IMAGE:
        check_image_fn(extension, data, limit=READER_MAX_IMAGE)
    if extension == '.pdf':
        validate_pdf(data, limit=READER_MAX_PDF)
    return adapter.send_bytes(data, READER_MIME[extension])


def project_pick(
    adapter: StudioRequestAdapter,
    req: dict[str, Any],
    *,
    pick_parent_fn: Callable[..., Any],
) -> None:
    if not adapter.authorize('picker'):
        return adapter.send_error_json('只有当前编辑器明确点击才能选择本机文件夹', 403)
    domain = adapter.domain
    operation = req.get('action')
    doc_id = domain.doc_id(req)
    if operation not in ('create', 'migrate'):
        raise ValueError('未知目录选择操作')
    if operation == 'migrate' and domain.server.project_path(doc_id) is None:
        raise ValueError('不能迁移未正式保存的项目')
    parent = pick_parent_fn()
    if parent is None:
        return adapter.send_json({'ok': False, 'error': '用户取消选择工程父目录'}, 409)
    with domain.server.lock:
        selection = domain.server.registry.new_selection(
            operation,
            doc_id,
            parent,
            req.get('project_name', ''),
        )
    return adapter.send_json({'ok': True, **selection})


def project_migrate(adapter: StudioRequestAdapter, req: dict[str, Any]) -> None:
    domain = adapter.domain
    doc_id = domain.doc_id(req)
    if doc_id in ('new', 'legacy'):
        raise ValueError('请先打开有项目 ID 的报告进行迁移')
    folder, old, _, _ = domain.context(doc_id)
    domain.verify_revision(req, old)
    target = domain.server.registry.consume_selection(req.get('selection_token'), 'migrate', doc_id)
    files = copy_project_tree(folder, target)
    try:
        domain.server.registry.register(doc_id, target)
    except Exception as exc:
        raise RuntimeError('项目复制完成但登记位置失败；新目录仍在，请核对后再处理') from exc
    return adapter.send_json({
        'ok': True,
        'document_id': doc_id,
        'project_path': str(target),
        'backup_original': str(folder),
        'files_verified': files,
        'revision': digest((target / 'report.md').read_bytes()),
    })


def project_open(
    adapter: StudioRequestAdapter,
    *,
    pick_parent_fn: Callable[..., Any],
) -> None:
    if not adapter.authorize('picker'):
        return adapter.send_error_json('仅允许编辑器显式选择已存在工程', 403)
    domain = adapter.domain
    directory = pick_parent_fn(open_existing=True)
    if directory is None:
        return adapter.send_error_json('已取消打开工程', 409)
    project = _trusted_project_directory(directory)
    if project == domain.server.workspace or domain.server.workspace in project.parents:
        raise ValueError('这是旧版内部目录，请通过最近打开并迁移')
    with domain.server.lock:
        for doc_id, root in domain.server.registry.mapping.items():
            if Path(root) == project:
                return adapter.send_json({
                    'ok': True,
                    'document_id': doc_id,
                    'project_path': str(project),
                    'already_open': True,
                })
        raw = (project / 'report.md').read_bytes()
        if len(raw) > 10 * 1024 * 1024:
            raise ValueError('report.md 超过编辑器支持大小')
        raw.decode('utf-8')
        doc_id = uuid.uuid4().hex
        domain.server.registry.register(doc_id, project)
    return adapter.send_json({'ok': True, 'document_id': doc_id, 'project_path': str(project)})


def assets_housekeeping_scan(adapter: StudioRequestAdapter, req: dict[str, Any]) -> None:
    if not adapter.authorize('asset-housekeeping'):
        return adapter.send_error_json('只有当前编辑器主动操作才能整理工程素材', 403)
    return adapter.send_json(adapter.domain.housekeeping_scan(req))


def assets_housekeeping_trash(adapter: StudioRequestAdapter, req: dict[str, Any]) -> None:
    if not adapter.authorize('asset-housekeeping'):
        return adapter.send_error_json('只有当前编辑器主动操作才能整理工程素材', 403)
    return adapter.send_json(adapter.domain.housekeeping_trash(req))


def assets_housekeeping_restore(adapter: StudioRequestAdapter, req: dict[str, Any]) -> None:
    if not adapter.authorize('asset-housekeeping'):
        return adapter.send_error_json('只有当前编辑器主动操作才能整理工程素材', 403)
    return adapter.send_json(adapter.domain.housekeeping_restore(req))


def assets_housekeeping_purge(adapter: StudioRequestAdapter, req: dict[str, Any]) -> None:
    if not adapter.authorize('asset-housekeeping'):
        return adapter.send_error_json('只有当前编辑器主动操作才能整理工程素材', 403)
    return adapter.send_json(adapter.domain.housekeeping_purge(req))
