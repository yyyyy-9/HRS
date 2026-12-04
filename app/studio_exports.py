"""Snapshot verification, HTML/module/PDF/Word export handlers, and report workspace actions."""
from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import shutil
import tempfile
from typing import Any, Callable
import uuid

from asset_paths import asset_file
from asset_validation import LIMIT_IMAGE, check_image, clean_asset_name
from color_theme import normalize as normalize_color_theme, read as read_color_theme
import document_timestamps as block_times
from file_io import atomic_write, digest, write_json
from project_workspace import is_link, validate_project_name
from render_profile import (
    new_options,
    normalize as normalize_profile,
    normalize_options,
    read as read_profile,
    read_options,
    require_output,
)
from report_contract import analyze as analyze_report_contract
from report_workspace import (
    ORIGIN_FILE,
    SCHEMA as REPORT_WORKSPACE_SCHEMA,
    CopyAsset,
    Progress,
    apply_sync,
    freeze_origin,
    info as report_workspace_info,
    lifecycle as report_lifecycle,
    list_reports,
    plan_sync,
)
from studio_domain import StudioRequestAdapter, StudioWorkspaceDomain, resolve_domain
from word_export import acknowledge_word_notices, export_notices, remember_export_notices


def readonly_export_snapshot(
    target: StudioWorkspaceDomain | StudioRequestAdapter,
    req: dict[str, Any],
    *,
    validate: bool = True,
    progress: Any = None,
    check_image_fn: Callable[..., Any] = check_image,
) -> dict[str, Any]:
    """Freeze/check the asset dependency graph without changing any project files."""
    domain = resolve_domain(target)
    doc_id = domain.doc_id(req)
    folder, original, _, _ = domain.context(doc_id, domain.template(req))
    if req.get('revision') != digest(original):
        raise RuntimeError('正式文档版本已经变化，导出已中止，请重新载入')
    text = req.get('markdown')
    if not isinstance(text, str) or len(text.encode('utf-8')) > 10 * 1024 * 1024:
        raise ValueError('待导出的 Markdown 大小无效')
    ir = analyze_report_contract(text)
    if domain.has_markdown_file(doc_id):
        from markdown_file import require_text_only
        require_text_only(text)
    invalid = [d for d in ir['diagnostics'] if d['severity'] == 'error']
    if validate:
        if invalid:
            raise ValueError('导出结构错误：' + invalid[0]['message'])
        require_output(
            ir,
            req.get('render_profile', read_profile(folder)),
            req.get('accept_numbered_headings') is True,
        )
    draft_id = domain.draft_id(req)
    domain.verify_draft_owner(draft_id, doc_id)
    draft_assets = domain.server.draft_path(draft_id) / 'assets'
    mode = req.get('source_mode', 'recompilable')
    if mode not in ('reading', 'recompilable'):
        raise ValueError('源文件策略不支持')
    if mode == 'reading':
        names = req.get('display_assets')
        if not isinstance(names, list) or len(names) > 100 or not all(isinstance(x, str) for x in names):
            raise ValueError('阅读版显示附件列表无效')
        permitted = set(ir['assets'])
        resources = sorted({'assets/' + clean_asset_name(name) for name in names})
        if not set(resources) <= permitted:
            raise ValueError('显示附件不属于当前 Markdown')
    else:
        resources = ir['assets']
    result: dict[str, dict[str, Any]] = {}
    for resource in resources:
        if progress:
            progress.check()
        if not isinstance(resource, str) or not resource.startswith('assets/'):
            raise ValueError('导出资源路径不合法')
        name = clean_asset_name(resource[len('assets/'):])
        staged = asset_file(draft_assets, name)
        current = asset_file(folder / 'assets', name) if folder is not None else None
        if staged.is_file() and not is_link(staged):
            asset = staged
        elif current is not None and current.is_file() and not is_link(current):
            asset = current
        else:
            raise ValueError('导出资源不存在：assets/' + name)
        if asset.stat().st_size > LIMIT_IMAGE:
            raise ValueError('原始附件超过单图大小限制：assets/' + name)
        raw = asset.read_bytes()
        check_image_fn(asset.suffix.lower(), raw)
        result[name] = {'sha256': digest(raw), 'bytes': len(raw)}
    return {
        'files': result,
        'revision': digest(original),
        'markdown_sha256': digest(text.encode('utf-8')),
    }


def checked_export_snapshot(
    target: StudioWorkspaceDomain | StudioRequestAdapter,
    req: dict[str, Any],
    *,
    check_image_fn: Callable[..., Any] = check_image,
) -> dict[str, Any]:
    snap = readonly_export_snapshot(target, req, check_image_fn=check_image_fn)
    expected = req.get('asset_hashes')
    actual_hashes = {name: info['sha256'] for name, info in snap['files'].items()}
    if not isinstance(expected, dict) or expected != actual_hashes:
        raise RuntimeError('导出前后原始附件校验不一致')
    if req.get('markdown_sha256') != snap['markdown_sha256']:
        raise RuntimeError('导出时 Markdown 快照发生变化')
    return snap


def checked_export_html(req: dict[str, Any], *, audit_fn: Callable[[str], None]) -> str:
    html = req.get('html')
    if not isinstance(html, str) or len(html.encode('utf-8')) > 36 * 1024 * 1024:
        raise ValueError('导出 HTML 超过 36 MiB')
    audit_fn(html)
    return html


def store_html_export(
    adapter: StudioRequestAdapter,
    req: dict[str, Any],
    *,
    audit_fn: Callable[[str], None],
    check_image_fn: Callable[..., Any] = check_image,
) -> None:
    domain = adapter.domain
    doc_id = domain.doc_id(req)
    folder, _, _, _ = domain.context(doc_id, domain.template(req))
    if folder is None:
        raise ValueError('请先创建工程目录，导出不能直接放在 Downloads')
    if (
        domain.server.require_project_location
        and not domain.has_external_project(doc_id)
        and not domain.has_markdown_file(doc_id)
    ):
        raise ValueError('请先把旧文档迁移到独立工程目录后再导出')
    snap = checked_export_snapshot(domain, req, check_image_fn=check_image_fn)
    html = checked_export_html(req, audit_fn=audit_fn)
    kind = '归档' if req.get('source_mode') == 'recompilable' else '阅读'
    quality = req.get('quality', 'standard')
    if quality not in ('compact', 'standard', 'print', 'original'):
        raise ValueError('导出图像质量无效')
    date = datetime.now().strftime('%Y%m%d_%H%M%S')
    prefix = '笔记' if normalize_profile(req.get('render_profile')) == 'free' else '报告'
    filename = f'{prefix}_{kind}_{quality}_{date}.html'
    output = domain.server.output_path(doc_id, folder)
    if is_link(output):
        raise ValueError('output 目录不能指向符号链接')
    output.mkdir(exist_ok=True)
    target = output / filename
    if target.exists():
        target = output / f'{prefix}_{kind}_{quality}_{date}_{uuid.uuid4().hex[:6]}.html'
    atomic_write(target, html.encode('utf-8'))
    try:
        after = readonly_export_snapshot(domain, req, check_image_fn=check_image_fn)
        if after['files'] != snap['files'] or after['revision'] != snap['revision']:
            raise RuntimeError('导出后检测到工程文件变更；输出不作为可靠归档')
    except Exception:
        try:
            target.unlink()
        except OSError:
            pass
        raise
    return adapter.send_json({
        'ok': True,
        'path': str(target),
        'filename': target.name,
        'bytes': target.stat().st_size,
        'document_id': doc_id,
        'quality': quality,
        'source_mode': req.get('source_mode'),
        'result_token': domain.server.word_export.result(target),
    })


def handle_module_exports(
    adapter: StudioRequestAdapter,
    action: str,
    req: dict[str, Any],
    *,
    audit_fn: Callable[[str], None],
    check_image_fn: Callable[..., Any] = check_image,
) -> None:
    domain = adapter.domain
    store = domain.server.module_exports
    if action == 'begin':
        if normalize_profile(req.get('render_profile')) != 'free':
            raise ValueError('专题分册只适用于自由笔记')
        doc_id = domain.doc_id(req)
        folder, original, _, _ = domain.context(doc_id, domain.template(req))
        if (
            folder is None
            or domain.server.require_project_location
            and not domain.has_external_project(doc_id)
            and not domain.has_markdown_file(doc_id)
        ):
            raise ValueError('请先确定工程目录')
        if req.get('revision') != digest(original):
            raise RuntimeError('正式文档已变化，请重新载入')
        text = req.get('markdown')
        if (
            not isinstance(text, str)
            or len(text.encode('utf8')) > 10 * 1024 * 1024
            or digest(text.encode('utf8')) != req.get('source_sha256')
        ):
            raise ValueError('分册源快照无效')
        domain.verify_draft_owner(domain.draft_id(req), doc_id)
        context = {key: req.get(key) for key in ('document_id', 'draft_id', 'revision', 'source_sha256')}
        context['folder'] = folder
        token = store.begin(context, req.get('titles'))
        return adapter.send_json({'ok': True, 'token': token})
    token = req.get('token')
    job = store.get(token)
    for key in ('document_id', 'draft_id', 'revision', 'source_sha256'):
        if req.get(key) != job['context'][key]:
            raise RuntimeError('分册源绑定已变化，请重新导出')
    if action == 'cancel':
        store.cancel(token)
        return adapter.send_json({'ok': True})
    if action == 'stage':
        checked_export_snapshot(domain, req, check_image_fn=check_image_fn)
        html = checked_export_html(req, audit_fn=audit_fn)
        if req.get('source_mode') not in ('reading', 'recompilable') or normalize_profile(req.get('render_profile')) != 'free':
            raise ValueError('分册必须为自由笔记 HTML')
        request = {key: value for key, value in req.items() if key not in ('html', 'token', 'index')}
        store.stage(token, req.get('index'), html.encode('utf8'), request)
        return adapter.send_json({'ok': True, 'staged': len(job['parts'])})
    if action == 'finish':
        count = len(job['names'])
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = ('笔记_分册_' + stamp + '.zip') if count > 1 else job['names'][0][4:-5] + '_' + stamp + '.html'
        stem, suffix = Path(filename).stem, Path(filename).suffix
        attempt = 2
        output = domain.server.output_path(job['context']['document_id'], job['context']['folder'])
        while (output / filename).exists():
            filename = f'{stem}_{attempt}{suffix}'
            attempt += 1
        target, names = store.finish(
            token,
            output,
            filename,
            lambda item_req: checked_export_snapshot(domain, item_req, check_image_fn=check_image_fn),
        )
        return adapter.send_json({
            'ok': True,
            'filename': target.name,
            'path': str(target),
            'bytes': target.stat().st_size,
            'modules': names,
            'document_id': req['document_id'],
            'result_token': domain.server.word_export.result(target),
        })
    raise ValueError('未知分册导出操作')


def store_pdf_export(
    adapter: StudioRequestAdapter,
    req: dict[str, Any],
    *,
    audit_fn: Callable[[str], None],
    render_pdf_fn: Callable[[Path, Path], None],
    check_image_fn: Callable[..., Any] = check_image,
) -> None:
    domain = adapter.domain
    doc_id = domain.doc_id(req)
    with domain.server.lock:
        folder, _, _, _ = domain.context(doc_id, domain.template(req))
        if folder is None:
            raise ValueError('请先建立工程再输出 PDF')
        if (
            domain.server.require_project_location
            and not domain.has_external_project(doc_id)
            and not domain.has_markdown_file(doc_id)
        ):
            raise ValueError('请先迁移旧报告的独立工程目录')
        snap = readonly_export_snapshot(domain, req, check_image_fn=check_image_fn)
        expected_hashes = {name: info['sha256'] for name, info in snap['files'].items()}
        if req.get('markdown_sha256') != snap['markdown_sha256'] or req.get('asset_hashes') != expected_hashes:
            raise RuntimeError('PDF 编译前 Markdown 或附件版本发生变化')
    html = req.get('html')
    if not isinstance(html, str) or len(html.encode('utf-8')) > 36 * 1024 * 1024:
        raise ValueError('生成 PDF 的 HTML 超过 36 MiB')
    audit_fn(html)
    with tempfile.TemporaryDirectory(prefix='hrs_pdf_output_') as tmp:
        html_path = Path(tmp) / 'source.html'
        pdf_path = Path(tmp) / 'result.pdf'
        atomic_write(html_path, html.encode('utf-8'))
        render_pdf_fn(html_path, pdf_path)
        body = pdf_path.read_bytes()
        if not body.startswith(b'%PDF-'):
            raise RuntimeError('浏览器未生成 PDF 文件')
    with domain.server.lock:
        if readonly_export_snapshot(domain, req, check_image_fn=check_image_fn) != snap:
            raise RuntimeError('PDF 生成期间正式稿或附件发生变化，请重新导出')
        output = domain.server.output_path(doc_id, folder)
        if is_link(output):
            raise ValueError('项目 output 目录不能是链接')
        output.mkdir(exist_ok=True)
        prefix = '笔记' if normalize_profile(req.get('render_profile')) == 'free' else '报告'
        name = prefix + '_当前快照_' + datetime.now().strftime('%Y%m%d_%H%M%S') + '.pdf'
        target = output / name
        if target.exists():
            target = output / (prefix + '_当前快照_' + uuid.uuid4().hex[:8] + '.pdf')
        atomic_write(target, body)
        try:
            after = readonly_export_snapshot(domain, req, check_image_fn=check_image_fn)
            if snap != after:
                raise RuntimeError('PDF 输出后正式稿或附件发生变化')
        except Exception:
            try:
                target.unlink()
            except OSError:
                pass
            raise
    return adapter.send_json({
        'ok': True,
        'path': str(target),
        'filename': target.name,
        'bytes': len(body),
        'document_id': doc_id,
        'result_token': domain.server.word_export.result(target),
    })


def handle_word_export(
    adapter: StudioRequestAdapter,
    endpoint: str,
    req: dict[str, Any],
    *,
    pick_parent_fn: Callable[..., Any],
    pick_import_fn: Callable[..., Any],
    check_image_fn: Callable[..., Any] = check_image,
) -> None:
    if not adapter.authorize('picker'):
        return adapter.send_error_json('仅接受当前编辑器的显式 Word 导出操作', 403)
    domain = adapter.domain
    exporter = domain.server.word_export
    if endpoint == '/api/word/open':
        exporter.open_result(req.get('result_token'), req.get('folder') is True)
        return adapter.send_json({'ok': True})
    if endpoint == '/api/word/ack-notices':
        doc_id = domain.doc_id(req)
        if domain.has_markdown_file(doc_id):
            raise ValueError('直接编辑 Markdown 没有工程级 Word 告警记录')
        with domain.server.lock:
            folder, raw, _, _ = domain.context(doc_id, domain.template(req))
            if folder is None:
                raise ValueError('请先保存工程后再标记 Word 告警状态')
            acknowledge_word_notices(folder, current_sha256=digest(raw.removeprefix(b'\xef\xbb\xbf')))
        return adapter.send_json({'ok': True})
    with domain.server.lock:
        folder, _, _, _ = domain.context(domain.doc_id(req), domain.template(req))
        key = str(folder) if folder is not None else 'new:' + domain.draft_id(req)
    if endpoint == '/api/word/options':
        return adapter.send_json({
            'ok': True,
            **exporter.describe(key),
            'output_directory': str(domain.report_output(folder)) if folder else None,
        })
    if endpoint == '/api/word/set-default-template':
        return adapter.send_json({'ok': True, **exporter.set_default(key, req.get('template_token', 'default'))})
    if endpoint == '/api/word/pick-runtime':
        chosen = pick_parent_fn(title='选择当前版 word_support 组件目录，或解压后的配套 Full 根目录')
        if chosen is None:
            return adapter.send_json({'ok': True, 'cancelled': True})
        exporter.select_bundle(chosen)
        return adapter.send_json({'ok': True, **exporter.describe(key)})
    if endpoint == '/api/word/pick-formula':
        chosen = pick_import_fn(word_formula=True)
        if chosen is None:
            return adapter.send_json({'ok': True, 'cancelled': True})
        exporter.select_formula(chosen)
        return adapter.send_json({'ok': True, **exporter.describe(key)})
    if endpoint == '/api/word/pick-template':
        chosen = pick_import_fn(word_template=True)
        if chosen is None:
            return adapter.send_json({'ok': True, 'cancelled': True})
        return adapter.send_json({'ok': True, **exporter.select_template(key, chosen)})
    if endpoint == '/api/word/discard':
        exporter.discard(key, req.get('job_token'))
        return adapter.send_json({'ok': True})
    if endpoint not in ('/api/word/prepare', '/api/word/export'):
        return adapter.send_error_json('Word 接口不存在', 404)
    if endpoint == '/api/word/prepare':
        temporary = tempfile.TemporaryDirectory(prefix='hrs-word-export-')
        try:
            snapshot = Path(temporary.name) / 'snapshot'
            snapshot.mkdir()
            (snapshot / 'assets').mkdir()
            with domain.server.lock:
                doc_id = domain.doc_id(req)
                folder, _, _, _ = domain.context(doc_id, domain.template(req))
                if folder is None:
                    raise ValueError('请先创建独立工程，再导出到工程 output/ 目录')
                if (
                    domain.server.require_project_location
                    and not domain.has_external_project(doc_id)
                    and not report_workspace_info(folder, domain.server.workspace)
                ):
                    raise ValueError('请先把旧文档迁移到独立工程目录后再导出')
                checked = {**req, 'render_profile': 'engineering', 'source_mode': 'recompilable'}
                freeze = readonly_export_snapshot(domain, checked, check_image_fn=check_image_fn)
                key = str(folder)
                template, template_sha = exporter.template(key, req.get('template_token', 'default'))
                draft_assets = domain.server.draft_path(domain.draft_id(req)) / 'assets'
                for name, info in freeze['files'].items():
                    staged = asset_file(draft_assets, name)
                    source = staged if staged.is_file() else asset_file(folder / 'assets', name)
                    raw = source.read_bytes()
                    if digest(raw) != info['sha256']:
                        raise RuntimeError('冻结 Word 附件时源图发生变化，请重新导出')
                    atomic_write(asset_file(snapshot / 'assets', name), raw)
                (snapshot / 'report.md').write_bytes(req['markdown'].encode('utf8'))
                write_json(snapshot / 'meta.json', {
                    'render_profile': normalize_profile(req.get('render_profile')),
                    'render_options': normalize_options(req.get('render_options')),
                })
                origin = folder / 'bridge-origin.json'
                if origin.is_file() and not is_link(origin):
                    shutil.copyfile(origin, snapshot / origin.name)
                if readonly_export_snapshot(domain, checked, check_image_fn=check_image_fn) != freeze:
                    raise RuntimeError('冻结期间工程已变化，请重新导出')
            prepared = exporter.prepare(key, temporary, dict(req), freeze, template, template_sha)
            return adapter.send_json({'ok': True, **prepared})
        except Exception:
            temporary.cleanup()
            raise
    if not exporter.running.acquire(blocking=False):
        raise RuntimeError('已有 Word 导出正在进行，请稍后再试')
    job = None
    try:
        job = exporter.take(key, req.get('job_token'))
        with domain.server.lock:
            current = readonly_export_snapshot(
                domain,
                {**job['request'], 'render_profile': 'engineering', 'source_mode': 'recompilable'},
                check_image_fn=check_image_fn,
            )
            if current != job['freeze']:
                raise RuntimeError('Word 准备后附件或源文件已改变，请重新生成')
            output = domain.report_output(folder)
            if is_link(output):
                raise ValueError('output 目录不能指向符号链接')
            output.mkdir(exist_ok=True)
            stem = validate_project_name(req.get('filename', '报告_Word'))
            stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            target = output / f'{stem}_{stamp}_{uuid.uuid4().hex[:6]}.docx'
            working_copy = job['request']['markdown'].encode('utf8') != (folder / 'report.md').read_bytes()
        receipt = exporter.convert(job, target, req.get('model'))
        source_sha256 = job['freeze']['markdown_sha256']
        notices = export_notices(receipt.get('diagnostics'), source_sha256)
        warnings: list[str] = []
        try:
            remember_export_notices(folder, source_sha256, notices)
        except OSError:
            warnings.append('本次告警由 Word 同名来源映射保留，工程内的告警记录未能更新')
        try:
            exporter.remember(key, job['template'], job['request'].get('word_options'))
        except OSError:
            warnings.append('本次模板偏好未能保存')
        return adapter.send_json({
            'ok': True,
            'path': str(target),
            'filename': target.name,
            'bytes': target.stat().st_size,
            'result_token': exporter.result(target),
            'markdown_sha256': source_sha256,
            'working_copy': working_copy,
            'preference_warning': 'Word 已生成 · ' + '；'.join(warnings) if warnings else None,
            'word_notices': notices,
            'receipt': receipt,
        })
    finally:
        if job is not None:
            job['temporary'].cleanup()
        exporter.running.release()


def create_report_workspace(
    target: StudioWorkspaceDomain | StudioRequestAdapter,
    req: dict[str, Any],
    progress: Progress,
    *,
    check_image_fn: Callable[..., Any] = check_image,
) -> dict[str, Any]:
    domain = resolve_domain(target)
    doc_id = domain.doc_id(req)
    draft_id = domain.draft_id(req)
    progress.check(phase='验证来源')
    folder, original, template, _ = domain.context(doc_id, domain.template(req))
    if req.get('revision') != digest(original):
        raise RuntimeError('原稿版本已变化，请重新载入后提取')
    full = req.get('full_markdown')
    if (
        not isinstance(full, str)
        or len(full.encode('utf8')) > 10 * 1024 * 1024
        or digest(full.encode('utf8')) != req.get('source_sha256')
    ):
        raise ValueError('临时稿来源快照无效')

    def same_source() -> bool:
        if digest(domain.context(doc_id, template)[1]) != req['revision']:
            return False
        if full.encode('utf8') == original:
            return True
        draft = domain.server.read_draft(draft_id)
        return (
            draft['document_id'] == doc_id
            and draft['base_revision'] == req['revision']
            and draft['markdown'] == full
        )

    if not same_source():
        raise RuntimeError('来源草稿尚未确认或已变化，请重新提取')
    transfer = {**req, 'source_mode': 'recompilable', 'render_profile': 'free'}
    snapshot = readonly_export_snapshot(
        domain,
        transfer,
        validate=False,
        progress=progress,
        check_image_fn=check_image_fn,
    )
    total = sum(entry['bytes'] for entry in snapshot['files'].values())
    if total > 512 * 1024 * 1024:
        raise ValueError('临时报告附件超过512 MiB')
    progress.check(phase='复制附件', bytes_total=total)
    assets: dict[str, CopyAsset] = {}
    roots = [domain.server.draft_path(draft_id) / 'assets', folder / 'assets' if folder else None]
    for name, expected in snapshot['files'].items():
        asset = next(
            (root / name for root in roots if root and (root / name).is_file() and not is_link(root / name)),
            None,
        )
        if asset is None:
            raise ValueError('附件缺失：' + name)
        assets[name] = CopyAsset(asset, expected['sha256'], progress)
    descriptor: dict[str, Any] = {
        'schema': REPORT_WORKSPACE_SCHEMA,
        'origin_document_id': doc_id,
        'origin_draft_id': draft_id,
        'origin_revision': req['revision'],
        'origin_template': template,
        'source_sha256': req['source_sha256'],
        'title': str(req.get('title', '临时工程报告'))[:500],
    }
    origin_snapshot = freeze_origin(full, req['markdown'], req.get('sync'), doc_id)
    descriptor['sync_available'] = origin_snapshot is not None and folder is not None and original == full.encode('utf8')
    if origin_snapshot:
        descriptor['sync'] = origin_snapshot['mapping']
    created, new_id = domain.create_with_assets(
        req['markdown'],
        'engineering',
        'engineering',
        assets,
        progress=progress,
        meta_extra={
            'report_workspace': descriptor,
            'render_profile': 'engineering',
            'block_timestamps': block_times.reconcile(
                req['markdown'],
                domain.timestamp_request(req, full),
                observed=False,
                projection=True,
            ),
            'render_options': new_options('engineering'),
            'color_theme': normalize_color_theme(req.get('color_theme')),
        },
    )

    def rollback() -> None:
        if created.parent.resolve() != domain.server.workspace.resolve() or created.name != new_id or is_link(created):
            raise OSError('取消清理目标不属于本次创建')
        shutil.rmtree(created)

    progress.rollback = rollback
    try:
        if origin_snapshot:
            atomic_write(
                created / ORIGIN_FILE,
                (json.dumps(origin_snapshot, ensure_ascii=False, indent=2) + '\n').encode('utf8'),
            )
        progress.check(phase='核对快照')
        current_snap = readonly_export_snapshot(
            domain,
            transfer,
            validate=False,
            progress=progress,
            check_image_fn=check_image_fn,
        )
        if not same_source() or current_snap != snapshot:
            raise RuntimeError('提取完成前来源或资源已变化')
    except Exception:
        rollback()
        progress.rollback = None
        raise
    return {'ok': True, 'document_id': new_id, 'report_workspace': descriptor, 'assets': snapshot['files']}


def handle_report_workspace(
    adapter: StudioRequestAdapter,
    req: dict[str, Any],
    *,
    check_image_fn: Callable[..., Any] = check_image,
) -> None:
    if not adapter.authorize('picker'):
        return adapter.send_error_json('临时工程页需要当前编辑器主动操作', 403)
    domain = adapter.domain
    doc_id = domain.doc_id(req)
    draft_id = domain.draft_id(req)
    owner = (doc_id, draft_id)
    action = req.get('action')
    if action in ('status', 'cancel'):
        status_payload = domain.server.workspace_jobs.status(req.get('job_token'), owner, cancel=action == 'cancel')
        return adapter.send_json({'ok': True, **status_payload})
    domain.verify_draft_owner(draft_id, doc_id)
    if action in ('sync-plan', 'sync-apply'):
        folder, original, _, _ = domain.context(doc_id, domain.template(req))
        descriptor = report_workspace_info(folder, domain.server.workspace)
        if descriptor is None:
            raise ValueError('仅本机临时工程稿可以同步来源')
        domain.verify_revision(req, original)
        readonly_export_snapshot(
            domain,
            {**req, 'source_mode': 'recompilable'},
            validate=False,
            check_image_fn=check_image_fn,
        )
        origin, source_raw, origin_template, origin_theme = domain.context(
            descriptor['origin_document_id'],
            descriptor['origin_template'],
        )
        if origin is None:
            raise ValueError('请先正式保存来源工程')
        for item in domain.server.pending_drafts(descriptor['origin_document_id']):
            draft = domain.server.read_draft(item['draft_id'])
            if draft['base_revision'] == digest(source_raw) and draft['markdown'].encode('utf8') != source_raw:
                raise ValueError('来源有未保存的恢复草稿，请先处理源稿修改；不会覆盖该草稿')
        roots = [domain.server.draft_path(draft_id) / 'assets', folder / 'assets']
        if action == 'sync-plan':
            result = plan_sync(folder, origin, descriptor, req, roots)
        else:
            result = apply_sync(
                folder,
                origin,
                descriptor,
                req,
                roots,
                after_commit=lambda candidate: domain.store_meta(
                    origin,
                    descriptor['origin_document_id'],
                    candidate.decode('utf8'),
                    origin_template,
                    origin_theme,
                    read_profile(origin),
                    read_options(origin),
                    read_color_theme(origin),
                ),
            )
        return adapter.send_json({'ok': True, **result})
    if action == 'list':
        listed = list_reports(
            domain.server.workspace,
            doc_id,
            draft_id,
            offset=req.get('offset', 0),
            limit=req.get('limit', 30),
            include_archived=req.get('include_archived') is True,
            include_trash=req.get('include_trash') is True,
            source_sha256=req.get('source_sha256'),
        )
        return adapter.send_json({'ok': True, **listed})
    if action in ('archive', 'unarchive', 'trash', 'restore'):
        target = req.get('target_document_id')
        root = domain.server.workspace / ('.report-workspace-trash' if action == 'restore' else '')
        descriptor = report_workspace_info(root / str(target), root)
        if (
            descriptor is None
            or descriptor['origin_document_id'] != doc_id
            or (doc_id == 'new' and descriptor.get('origin_draft_id') != draft_id)
        ):
            raise ValueError('临时稿不属于当前来源')
        with domain.server.lock:
            result = report_lifecycle(domain.server.workspace, target, action, req.get('target_revision'))
        return adapter.send_json({'ok': True, **result})
    if action == 'save-independent':
        folder, _, template, theme = domain.context(doc_id, domain.template(req))
        if report_workspace_info(folder, domain.server.workspace) is None:
            raise ValueError('仅临时工程稿使用此独立保存入口')
        ir = analyze_report_contract(req.get('markdown'))
        invalid = [d for d in ir['diagnostics'] if d['severity'] == 'error']
        if invalid:
            raise ValueError('工程文档结构错误：' + invalid[0]['message'])
        snapshot = readonly_export_snapshot(
            domain,
            {**req, 'source_mode': 'recompilable'},
            validate=False,
            check_image_fn=check_image_fn,
        )
        with domain.server.lock:
            target = domain.server.registry.consume_selection(req.get('selection_token'), 'create', 'new')
        roots = [domain.server.draft_path(draft_id) / 'assets', folder / 'assets']
        progress = Progress()
        assets: dict[str, CopyAsset] = {}
        for name, expected in snapshot['files'].items():
            asset = next((root / name for root in roots if (root / name).is_file() and not is_link(root / name)), None)
            if asset is None:
                raise ValueError('附件缺失：' + name)
            assets[name] = CopyAsset(asset, expected['sha256'], progress)

        def verify() -> None:
            current_snap = readonly_export_snapshot(
                domain,
                {**req, 'source_mode': 'recompilable'},
                validate=False,
                check_image_fn=check_image_fn,
            )
            if current_snap != snapshot:
                raise RuntimeError('独立保存期间来源或附件已变化')

        final, new_id = domain.create_with_assets(
            req['markdown'],
            template,
            theme,
            assets,
            target,
            meta_extra={
                'render_profile': 'engineering',
                'render_options': normalize_options(req.get('render_options')),
                'block_timestamps': domain.timestamp_request(req, req['markdown'], ir=ir),
                'color_theme': normalize_color_theme(req.get('color_theme')),
            },
            before_commit=verify,
        )
        return adapter.send_json({'ok': True, 'document_id': new_id, 'project_path': str(final)})
    if action == 'start':
        token = domain.server.workspace_jobs.submit(
            owner,
            lambda progress: create_report_workspace(domain, dict(req), progress, check_image_fn=check_image_fn),
        )
        return adapter.send_json({'ok': True, 'job_token': token})
    if action == 'create':
        return adapter.send_json(create_report_workspace(domain, req, Progress(), check_image_fn=check_image_fn))
    raise ValueError('未知临时工程页操作')


def export_preflight(
    adapter: StudioRequestAdapter,
    req: dict[str, Any],
    *,
    check_image_fn: Callable[..., Any] = check_image,
) -> None:
    from local_links import text_only_file_links

    domain = adapter.domain
    snap = readonly_export_snapshot(domain, req, check_image_fn=check_image_fn)
    stamps = block_times.validate(req.get('block_timestamps'))
    if stamps is None:
        folder, raw, _, _ = domain.context(domain.doc_id(req), domain.template(req))
        stamps = block_times.load(folder, raw.decode('utf-8-sig'))
    stamps = block_times.reconcile(req['markdown'], stamps, observed=False, projection=True)
    total = sum(meta['bytes'] for meta in snap['files'].values())
    adapter.send_json({
        'ok': True,
        'files': snap['files'],
        'asset_count': len(snap['files']),
        'source_bytes': total,
        'text_only_file_links': text_only_file_links(req.get('file_links', [])),
        'revision': snap['revision'],
        'markdown_sha256': snap['markdown_sha256'],
        'block_timestamps': stamps,
    })


def export_verify(
    adapter: StudioRequestAdapter,
    req: dict[str, Any],
    *,
    check_image_fn: Callable[..., Any] = check_image,
) -> None:
    snap = readonly_export_snapshot(adapter.domain, req, check_image_fn=check_image_fn)
    expected = req.get('asset_hashes')
    if not isinstance(expected, dict) or expected != {key: item['sha256'] for key, item in snap['files'].items()}:
        raise RuntimeError('导出过程中工程附件被修改，请重新导出')
    if req.get('markdown_sha256') != snap['markdown_sha256']:
        raise RuntimeError('导出过程中 Markdown 快照发生变化')
    adapter.send_json({'ok': True, 'verified': len(snap['files']), 'revision': snap['revision']})


def pdf_snapshot(
    adapter: StudioRequestAdapter,
    req: dict[str, Any],
    *,
    audit_fn: Callable[[str], None],
    render_pdf_fn: Callable[[Path, Path], None],
) -> None:
    source = checked_export_html(req, audit_fn=audit_fn)
    with tempfile.TemporaryDirectory(prefix='studio_pdf_snapshot_') as tmp:
        html_file = Path(tmp) / 'report.html'
        pdf_file = Path(tmp) / 'report.pdf'
        atomic_write(html_file, source.encode('utf-8'))
        render_pdf_fn(html_file, pdf_file)
        adapter.send_bytes(pdf_file.read_bytes(), 'application/pdf', filename='报告_当前快照.pdf')


def legacy_export_html(
    adapter: StudioRequestAdapter,
    req: dict[str, Any],
    *,
    audit_fn: Callable[[str], None],
) -> None:
    source = checked_export_html(req, audit_fn=audit_fn)
    domain = adapter.domain
    doc_id = domain.doc_id(req)
    folder, old, _, _ = domain.context(doc_id, domain.template(req))
    if folder is None:
        raise ValueError('请先保存新文档')
    domain.verify_revision(req, old)
    target = domain.legacy_output(doc_id, folder) / '报告_单文件.html'
    atomic_write(target, source.encode('utf-8'))
    adapter.send_json({
        'ok': True,
        'document_id': doc_id,
        'filename': target.name,
        'bytes': target.stat().st_size,
        'path': str(target),
    })


def legacy_export_pdf(
    adapter: StudioRequestAdapter,
    req: dict[str, Any],
    *,
    audit_fn: Callable[[str], None],
    render_pdf_fn: Callable[[Path, Path], None],
) -> None:
    domain = adapter.domain
    doc_id = domain.doc_id(req)
    with domain.server.lock:
        folder, old, _, _ = domain.context(doc_id, domain.template(req))
        if folder is None:
            raise ValueError('请先保存新文档')
        domain.verify_revision(req, old)
        output = domain.legacy_output(doc_id, folder)
        html_file = output / '报告_单文件.html'
        if not html_file.is_file() or is_link(html_file):
            raise ValueError('请先导出最新 HTML，再生成 PDF')
        raw = html_file.read_text(encoding='utf-8')
    audit_fn(raw)
    with tempfile.TemporaryDirectory(prefix='studio_pdf_') as tmp:
        snap_html = Path(tmp) / 'source.html'
        target = Path(tmp) / 'report.pdf'
        atomic_write(snap_html, raw.encode('utf-8'))
        render_pdf_fn(snap_html, target)
        body = target.read_bytes()
    with domain.server.lock:
        _, current, _, _ = domain.context(doc_id, domain.template(req))
        domain.verify_revision(req, current)
        pdf_file = output / '报告_单文件.pdf'
        atomic_write(pdf_file, body)
        size = pdf_file.stat().st_size
    adapter.send_json({
        'ok': True,
        'document_id': doc_id,
        'filename': pdf_file.name,
        'bytes': size,
        'path': str(pdf_file),
    })
