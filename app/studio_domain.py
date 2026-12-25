"""HTTP-independent workspace domain service and explicit request-adapter protocol.

Decouples project/draft/snapshot/housekeeping business logic from
`BaseHTTPRequestHandler` so export/project modules and unit tests never reach
into private HTTP handler methods (`handler._*`).
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
from typing import Any, Callable, Protocol
import uuid

from asset_housekeeping import AssetHousekeeper
from asset_paths import asset_file
from color_theme import normalize as normalize_color_theme
import document_timestamps as block_times
from export_audit import document_title, template_info
from file_io import atomic_write, digest, write_json
from project_commit import report_lock
from project_workspace import is_link
from render_profile import normalize as normalize_profile, normalize_options
from report_workspace import CopyAsset, Progress, info as report_workspace_info

DRAFT_ID = re.compile(r'^[a-f0-9]{32}$')


class StudioActionError(ValueError):
    """Typed domain/authorization error carrying an explicit HTTP status code."""

    def __init__(self, message: str, *, status: int = 400, payload: dict[str, Any] | None = None):
        super().__init__(message)
        self.status = status
        self.payload = payload


class StudioRequestAdapter(Protocol):
    """Narrow public HTTP transport facade passed from `studio.Handler`."""

    domain: 'StudioWorkspaceDomain'
    server: Any

    def authorize(self, scope: str) -> bool: ...
    def query_params(self) -> dict[str, list[str]]: ...
    def send_json(self, obj: Any, status: int = 200) -> None: ...
    def send_error_json(self, message: str, status: int = 400) -> None: ...
    def send_bytes(self, data: bytes, mime: str, status: int = 200, filename: str | None = None) -> None: ...


class StudioWorkspaceDomain:
    """Pure workspace domain service bound only to `StudioServer` state (no HTTP)."""

    def __init__(self, server: Any) -> None:
        self.server = server

    def doc_id(self, req: dict[str, Any] | None = None, query: dict[str, list[str]] | None = None) -> str:
        if req is None:
            return (query or {}).get('document_id', ['legacy'])[0]
        return req.get('document_id', 'legacy')

    def template(self, req: dict[str, Any] | None = None, query: dict[str, list[str]] | None = None) -> str:
        if req is None:
            return (query or {}).get('template', ['engineering'])[0]
        return req.get('template', 'engineering')

    def draft_id(self, req: dict[str, Any]) -> str:
        did = req.get('draft_id')
        if not isinstance(did, str) or not DRAFT_ID.fullmatch(did):
            raise ValueError('草稿 ID 无效')
        return did

    def has_markdown_file(self, doc_id: str) -> bool:
        return self.server.has_markdown_file(doc_id)

    def has_external_project(self, doc_id: str) -> bool:
        return self.server.has_external_project(doc_id)

    def context(self, doc_id: str, template: str = 'engineering') -> tuple[Path | None, bytes, str, str]:
        if doc_id == 'new':
            info = template_info(template)
            raw = info['markdown'].encode('utf-8')
            return None, raw, template, info['theme']
        folder = self.server.project_path(doc_id)
        raw = self.server.source_path(doc_id).read_bytes()
        try:
            meta = json.loads((folder / 'meta.json').read_text(encoding='utf-8'))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            meta = {}
        return folder, raw, meta.get('template', 'engineering'), meta.get('theme', 'engineering')

    def verify_revision(self, req: dict[str, Any], raw: bytes) -> None:
        current = digest(raw)
        if req.get('revision') != current:
            raise StudioActionError(
                '源文件已由其他窗口或程序修改；请重新载入，避免覆盖。',
                status=409,
                payload={
                    'ok': False,
                    'error': '源文件已由其他窗口或程序修改；请重新载入，避免覆盖。',
                    'revision': current,
                },
            )

    def verify_draft_owner(self, draft_id: str, doc_id: str) -> dict[str, Any] | None:
        try:
            old = self.server.read_draft(draft_id)
        except ValueError:
            return
        if old['document_id'] != doc_id:
            raise ValueError('草稿与来源文档不匹配')
        return old

    def clear_draft(self, draft_id: str) -> None:
        folder = self.server.draft_path(draft_id)
        if folder.is_dir():
            shutil.rmtree(folder)

    def timestamp_request(
        self,
        req: dict[str, Any],
        text: str,
        previous: dict[str, Any] | None = None,
        ir: dict[str, Any] | None = None,
        *,
        source: tuple[Path | None, bytes] | None = None,
    ) -> dict[str, Any]:
        """One source-bound metadata path for drafts, saves, and archive restore."""
        restored = block_times.validate(req.get('block_timestamps'))
        if restored and restored['source_sha256'] == digest(text.encode('utf-8')):
            return block_times.reconcile(text, restored, observed=False, ir=ir)
        if source is None:
            doc_id = self.doc_id(req)
            folder, raw, _, _ = self.context(doc_id, self.template(req))
            if previous is None and req.get('draft_id'):
                previous = self.verify_draft_owner(self.draft_id(req), doc_id)
        else:
            folder, raw = source
        old = previous['markdown'] if previous else raw.decode('utf-8-sig')
        baseline = previous.get('block_timestamps') if previous else None
        baseline = baseline or block_times.load(folder, old, fresh=folder is None)
        return block_times.advance(old, text, baseline, hints=req.get('timestamp_hints'), ir=ir)

    def store_meta(
        self,
        folder: Path,
        doc_id: str,
        text: str,
        template: str,
        theme: str,
        render_profile: Any = None,
        render_options: Any = None,
        color_theme: Any = None,
        block_timestamps: Any = None,
    ) -> None:
        del doc_id
        path = folder / 'meta.json'
        try:
            existing = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
        except (OSError, ValueError):
            existing = {}
        if not isinstance(existing, dict):
            existing = {}
        now = datetime.now(timezone.utc).isoformat()
        info: dict[str, Any] = {
            **existing,
            'version': 2,
            'title': document_title(text),
            'template': template,
            'theme': theme,
            'render_profile': normalize_profile(
                render_profile if render_profile is not None else existing.get('render_profile')
            ),
            'render_options': normalize_options(
                render_options if render_options is not None else existing.get('render_options')
            ),
            'color_theme': normalize_color_theme(
                color_theme if color_theme is not None else existing.get('color_theme')
            ),
            'created': existing.get('created', now),
            'updated': now,
        }
        if block_timestamps is not None:
            info['block_timestamps'] = block_times.validate(block_timestamps)
        write_json(path, info)

    def create_with_assets(
        self,
        text: str,
        template: str,
        theme: str,
        assets: dict[str, Any],
        project_target: Path | None = None,
        meta_extra: dict[str, Any] | None = None,
        progress: Progress | None = None,
        before_commit: Callable[[], None] | None = None,
    ) -> tuple[Path, str]:
        doc_id = uuid.uuid4().hex
        final = project_target if project_target is not None else self.server.workspace / doc_id
        staging = final.parent / ('.new_' + doc_id)
        if final.exists() or is_link(final):
            raise ValueError('项目目录已存在')
        staging.mkdir(exist_ok=False)
        published = False
        try:
            staged_directory = staging.stat()
            (staging / 'assets').mkdir()
            (staging / 'output').mkdir()
            for name, data in assets.items():
                if progress:
                    progress.check()
                target = asset_file(staging / 'assets', name)
                target.parent.mkdir(parents=True, exist_ok=True)
                if isinstance(data, CopyAsset):
                    data.copy_to(target)
                else:
                    atomic_write(target, data)
            atomic_write(staging / 'report.md', text.encode('utf-8'))
            self.store_meta(staging, doc_id, text, template, theme)
            if meta_extra:
                meta = json.loads((staging / 'meta.json').read_text('utf8'))
                atomic_write(
                    staging / 'meta.json',
                    (json.dumps({**meta, **meta_extra}, ensure_ascii=False, indent=2) + '\n').encode('utf8'),
                )
            if progress:
                progress.check()
            if before_commit:
                before_commit()
            if final.exists() or is_link(final):
                raise ValueError('目标项目目录已被其他程序占用')
            staging.rename(final)
            published = True
            if project_target is not None:
                with self.server.lock:
                    self.server.registry.register(doc_id, final)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            if published and project_target is not None and not self.has_external_project(doc_id):
                try:
                    owned = os.path.samestat(staged_directory, final.lstat())
                except OSError:
                    owned = False
                if owned:
                    shutil.rmtree(final, ignore_errors=True)
            raise
        return final, doc_id

    def report_output(self, folder: Path) -> Path:
        info = report_workspace_info(folder, self.server.workspace)
        if info and info['origin_document_id'] != 'new':
            try:
                return self.server.project_path(info['origin_document_id']) / 'output'
            except (ValueError, OSError):
                pass
        return folder / 'output'

    def legacy_output(self, doc_id: str, folder: Path) -> Path:
        if (
            self.server.require_project_location
            and not self.has_external_project(doc_id)
            and not self.has_markdown_file(doc_id)
        ):
            raise ValueError('请先把旧文档迁移到独立工程目录后再导出')
        output = self.server.output_path(doc_id, folder)
        if is_link(output):
            raise ValueError('output 目录不能指向链接')
        output.mkdir(exist_ok=True)
        return output

    def asset_housekeeper(self, req: dict[str, Any]) -> AssetHousekeeper:
        doc_id = self.doc_id(req)
        folder, original, _, _ = self.context(doc_id, self.template(req))
        if folder is None:
            raise ValueError('请先正式保存工程再检查素材')
        if self.server.require_project_location and not self.has_external_project(doc_id):
            raise ValueError('请先将工程迁移到独立项目目录')
        if req.get('revision') != digest(original):
            raise StudioActionError('正式报告在扫描期间发生变化，请刷新后重试', status=409)
        return AssetHousekeeper(folder, self.server.drafts, doc_id)

    def housekeeping_scan(self, req: dict[str, Any]) -> dict[str, Any]:
        helper = self.asset_housekeeper(req)
        result = helper.scan()
        result['batches'] = helper.batches()
        result['trash'] = helper.trash_snapshot()
        return result

    def housekeeping_trash(self, req: dict[str, Any]) -> dict[str, Any]:
        helper = self.asset_housekeeper(req)
        return helper.move_to_trash(req.get('selected'), include_history=req.get('include_history') is True)

    def housekeeping_restore(self, req: dict[str, Any]) -> dict[str, Any]:
        helper = self.asset_housekeeper(req)
        return helper.restore(req.get('batch_id'))

    def housekeeping_purge(self, req: dict[str, Any]) -> dict[str, Any]:
        helper = self.asset_housekeeper(req)
        if req.get('confirmed') is not True:
            raise ValueError('请先确认永久清空回收区')
        with report_lock(helper.root):
            if digest((helper.root / 'report.md').read_bytes()) != req.get('revision'):
                raise RuntimeError('正式报告已变化，请重新检查')
            return helper.purge(req.get('trash_revision'))


def resolve_domain(target: StudioWorkspaceDomain | StudioRequestAdapter) -> StudioWorkspaceDomain:
    """Accept either a pure `StudioWorkspaceDomain` or an HTTP `StudioRequestAdapter`."""
    return target if isinstance(target, StudioWorkspaceDomain) else target.domain
