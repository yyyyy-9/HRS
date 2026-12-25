#!/usr/bin/env python3
"""HTML Report Studio - offline localhost report editor HTTP server.

Requires only Python standard library. Domain logic for HTML delivery auditing,
Word notices, asset uploads, project/reading-pack pickers, and export/workspace
transactions lives in dedicated companion modules.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import stat
import threading
from urllib.parse import parse_qs, quote, unquote, urlsplit
import webbrowser

from agent_readonly import BLOCKED_DIAGNOSTICS, project as project_contract
from asset_paths import asset_file
from asset_validation import ALLOWED_ASSET, check_image, clean_asset_name
from clipboard_graphics import ClipboardGraphic
from color_theme import normalize as normalize_color_theme, read as read_color_theme
import document_timestamps as block_times
from export_audit import (
    SVG_DOCUMENT_CSP,
    TEMPLATES,
    HtmlAudit,
    audit_export as _audit_export,
    document_title,
    render_pdf as _render_pdf,
    template_info,
)
from file_io import atomic_write, digest, write_json
from host_services import pick_browser
from interface_types import ApiError, DraftResponse, SaveResponse
from project_commit import backup_report, commit_report, report_lock
from document_history import inspect_document
from project_workspace import (
    ProjectRegistry,
    is_link,
    pick_import_file,
    pick_project_parent,
)
from reading_pack import ReadPackManager
from release_info import SOURCE_SPEC, load_release
from render_profile import (
    new_options,
    normalize as normalize_profile,
    normalize_options,
    output_checks,
    read as read_profile,
    read_options,
)
from report_contract import analyze as analyze_report_contract
from report_workspace import WorkspaceJobs, info as report_workspace_info
from studio_domain import StudioActionError, StudioWorkspaceDomain
import studio_exports
from studio_notices import load_word_notices
import studio_projects
import studio_uploads
from studio_uploads import native_clipboard_available
from word_export import WordExport
from word_import import WordImport

HERE = Path(__file__).resolve().parent
APP_MANIFEST_SHA256 = (
    hashlib.sha256((HERE / 'MANIFEST.json').read_bytes()).hexdigest()
    if (HERE / 'MANIFEST.json').is_file()
    else None
)
_identity = load_release()
VERSION = _identity['version']
PACKAGE_REVISION = _identity['package_revision']
RELEASE = _identity['release']
WEB = HERE / 'web'
WEB_RESOLVED = WEB.resolve()
DOCS_RESOLVED = (HERE / 'docs').resolve()
HERE_RESOLVED = HERE.resolve()
DEFAULT = HERE / 'projects' / 'demo'
LIMIT_JSON = 45 * 1024 * 1024
STATIC_CACHE_LIMIT = 512
KEEP_ALIVE_IDLE_SECONDS = 1.5
DOC_ID = re.compile(r'^[a-f0-9]{32}$')
DRAFT_ID = DOC_ID
# Byte-exact first-party reader scripts shipped by earlier releases, retained here
# as an explicit literal set for release-manifest verification and HTML audits.
LEGACY_READER_SHA256 = {'e8e7194f525941f5dc7676f006ead0e28a57570140cfc204566ac9d53e490e9c','0f4e02094e983617bde0c338f40faae679f512f3ac9aeb7003195075435f4f09','5e9740ef6c82b0f7b89930b20acd67d9047b7524188c9d44887d73984e6db954','8896897e18bbb62321f4de6d1eaae8f358a48cecaa092f739410bba7a582c742','285059b0e9759a0d2ddcecec186907a17f245fcfb4764251531dff1d868c8461','144e3ee2de81669c83ce3497796f2f7e62d35a9f2ebe044ecfb820e9b79b04d8','81e304255c212aae1ef28dd2e8cb51fc97580aac0c43a601054fcbd23e8958cd','1275a6830b70fb59cf07ac16be15e2dc5ce9c87b2af2345db2c3d2bf27dbeee8','4386a8a446949233a9e5170f96e453eb58e962b876451e4de88501084e0252db','43c2ccdad84ddf525d2b5f4a6bba651c37b94c53d9c65ac28dcd5c8317a3330a','4f06e316f1bdd62d20e5173f56af0ade63b8d9e326918d2b55e3e76ad96e4036','6feb1c196b0f5f231ce9fb11d68642fecd0f810ddf035284902f8778bb4b93b4','764f4333c55c29de9affc2cf53e5322f48443d400ab6cc212e6124812eb74219','782a99c76ee2b047239bc460cca74fc2895e9c275f415f3e967e40eb20a25bde','7f217047cc92ebc99211c63201762a3f89050564c20d5b5b38fb927d77ec74c3','8769a7ce7557c2c68b62c9ac1ec6e03c60c34b65e6757f3cd6121ca080bfe833','906c8d3447b0ccda8b7e71055e3bf7ef66e064506a27d33d05ad5e701a322473','949267a8c0f7b6615f723176597cc68baddfd689f3f964e8715d74d3c6dcc0c5','bb6ecd6c41f23bd618bbf109377f2895ec3fe35fa22c4d96b65da4ea818cb577','bd7ed68acf2f5d849a16142cece55b3bd5efa8dd033cb70ea7fb5d6d6a7344a3','c8ac801ae44f87fd341b1243654f33b8e867f0592e72e95435c35653fae26a97','dc69801f4091638ea113c99e29156ebac1c24ee6711f78d16b28af766f6a32c0','e311b36e32036747723d519fd7d15d341e8d69a494d5642dfa1bccefc035ff1f','e995e95d01162d97e254b75f17d34f9e460c332ef81cf40619091a91db3bc2d5','f478329753af6f59b00426e060dc2c12f95cb0000652433a861d09b0b5cce7ec','f85efdc2182e7b211fec5b39e7a840d3cefdf7ac9bbf03f1b219161ce139d144','302c3ad5d40c53a881a3d1e22d89abc3a01e738157d7e549634e8e2fb260dbc7','f7f6939204542c6bc6c73d4a4a1a57504ee287666baa68ac33f121fd706d692b', '51d2f950a71788019dc6dac978251162f7532b92616649b27985764af8b2b8ab', 'ee15eef0de07cd6999d2d77d36d628a0bef149d9a61d2b2653c4060c4c1d412a', '6fec7835c814eac44a1f4f651f24db29f3f65c013eec5324e2a5a3179edcc393', 'ca15afee5b237346444f31b6c63f34410b69556b86dd750c8e8bec79cefc7da2', 'a81f889785eef2f548088d414c7a530c70fc5f46421d1e2d33af3c6e264f2df5', 'dd623ff2a57aa9dd87e5368e52905452cf9a571f53218ce3560c67e5a80df280', 'a73d6cc06cef8ba22aa8ce1a65a56c35db8760bd6289f8daeb210e510133628a', '1e803f1ac6db22d33f33f118356622d8575fb850f5de612a40ea805a5faff842', '8b18c1f8a59a1ee7ef12a1a87893fc069af4bb5895d5b5c528e59ee90fb3cb91'}
_STATIC_MIME_TYPES = {
    '.js': 'application/javascript; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.html': 'text/html; charset=utf-8',
    '.txt': 'text/plain; charset=utf-8',
    '.md': 'text/plain; charset=utf-8',
    '.json': 'application/json; charset=utf-8',
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.webp': 'image/webp',
    '.svg': 'image/svg+xml',
    '.ico': 'image/x-icon',
    '.woff2': 'font/woff2',
    '.woff': 'font/woff',
    '.ttf': 'font/ttf',
    '.webmanifest': 'application/manifest+json',
}
_DOC_STATIC_EXTS = frozenset({'.html', '.md', '.json', '.png', '.jpg', '.jpeg', '.webp', '.svg'})
_PROJECT_ONLY_ROUTES = frozenset({
    '/api/project/migrate',
    '/api/import',
    '/api/upload',
    '/api/clipboard/paste',
    '/api/report-workspace',
    '/api/word/prepare',
    '/api/word/export',
})


def audit_export(html_document: str) -> None:
    return _audit_export(html_document, legacy_reader_sha256=LEGACY_READER_SHA256, web_root=WEB)


def render_pdf(html_file: Path, pdf_file: Path) -> None:
    return _render_pdf(html_file, pdf_file, browser_finder=pick_browser)


class StudioServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != 'nt'
    daemon_threads = True
    # Cover concurrent page-load bursts (76+ static scripts/styles + API calls) with headroom.
    request_queue_size = 256

    def __init__(
        self,
        addr,
        project: Path = DEFAULT,
        workspace: Path | None = None,
        require_project_location: bool = False,
    ):
        self.project = project.resolve()
        self.workspace = (workspace or self.project.parent).resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.project.mkdir(parents=True, exist_ok=True)
        (self.project / 'assets').mkdir(exist_ok=True)
        (self.project / 'output').mkdir(exist_ok=True)
        self.drafts = self.workspace / '.drafts'
        self.drafts.mkdir(exist_ok=True)
        self.doc = self.project / 'report.md'
        if not self.doc.exists():
            atomic_write(self.doc, b'# New report\n\n')
        self.registry = ProjectRegistry(self.workspace)
        from markdown_file import MarkdownFiles
        self.markdown_files = MarkdownFiles(self.workspace)
        self.require_project_location = require_project_location
        self.lock = threading.RLock()
        self.readpacks = ReadPackManager()
        self.word_export = WordExport(HERE, self.workspace)
        self.word_import = WordImport(self.word_export, self.workspace)
        from module_exports import ModuleExports
        self.module_exports = ModuleExports(self.workspace)
        self.workspace_jobs = WorkspaceJobs()
        from native_picker import configure as configure_picker_memory
        configure_picker_memory(self.workspace)
        self.domain = StudioWorkspaceDomain(self)
        self._static_cache: dict[Path, tuple[int, int, bytes, str]] = {}
        self._static_cache_lock = threading.Lock()
        self._shutting_down = False
        super().__init__(addr, Handler)

    def read_static_cached(self, dest: Path) -> tuple[bytes, str] | None:
        """Read a static asset using a stat-validated (mtime_ns, size) memory cache."""
        try:
            st = dest.stat()
        except OSError:
            return None
        if not stat.S_ISREG(st.st_mode):
            return None
        sig = (st.st_mtime_ns, st.st_size)
        with self._static_cache_lock:
            cached = self._static_cache.get(dest)
            if cached is not None and cached[0] == sig[0] and cached[1] == sig[1]:
                return cached[2], cached[3]
        try:
            raw = dest.read_bytes()
        except OSError:
            return None
        etag = f'"{digest(raw)}"'
        with self._static_cache_lock:
            if len(self._static_cache) >= STATIC_CACHE_LIMIT and dest not in self._static_cache:
                self._static_cache.clear()
            self._static_cache[dest] = (sig[0], sig[1], raw, etag)
        return raw, etag

    def shutdown(self):
        self._shutting_down = True
        super().shutdown()

    def server_close(self):
        self._shutting_down = True
        try:
            super().server_close()
        finally:
            self.word_import.close()
            self.workspace_jobs.close()
            self.module_exports.close()

    def has_markdown_file(self, doc_id: str) -> bool:
        with self.lock:
            return doc_id in self.markdown_files.mapping

    def has_external_project(self, doc_id: str) -> bool:
        with self.lock:
            return doc_id in self.registry.mapping

    def project_path(self, doc_id: str) -> Path | None:
        if doc_id == 'new':
            return None
        if doc_id == 'legacy':
            return self.project
        if not isinstance(doc_id, str) or not DOC_ID.fullmatch(doc_id):
            raise ValueError('文档 ID 无效')
        with self.lock:
            if doc_id in self.markdown_files.mapping:
                self.markdown_files.source(doc_id)
                return self.markdown_files.folder(doc_id)
            registered = self.registry.lookup(doc_id)
            if registered is not None:
                return registered
        result = self.workspace / doc_id
        if is_link(result) or not result.is_dir() or not (result / 'report.md').is_file():
            raise ValueError('文档不存在或已移动')
        return result

    def source_path(self, doc_id: str) -> Path | None:
        with self.lock:
            if doc_id in self.markdown_files.mapping:
                return self.markdown_files.source(doc_id)
        folder = self.project_path(doc_id)
        return folder / 'report.md' if folder is not None else None

    def output_path(self, doc_id: str, folder: Path) -> Path:
        with self.lock:
            if doc_id in self.markdown_files.mapping:
                return self.markdown_files.source(doc_id).parent
        return folder / 'output'

    def draft_path(self, draft_id: str) -> Path:
        if not isinstance(draft_id, str) or not DRAFT_ID.fullmatch(draft_id):
            raise ValueError('草稿 ID 无效')
        path = self.drafts / draft_id
        if is_link(path):
            raise ValueError('草稿目录不可为符号链接')
        return path

    def read_draft(self, draft_id: str) -> dict:
        path = self.draft_path(draft_id) / 'state.json'
        if not path.is_file() or is_link(path):
            raise ValueError('找不到恢复草稿')
        data = json.loads(path.read_text(encoding='utf-8'))
        doc_id = data.get('document_id')
        if data.get('draft_id') != draft_id or (
            doc_id not in ('new', 'legacy') and not DOC_ID.fullmatch(str(doc_id or ''))
        ):
            raise ValueError('草稿的文档绑定无效')
        try:
            data['block_timestamps'] = block_times.validate(data.get('block_timestamps'))
        except (ValueError, TypeError):
            data.pop('block_timestamps', None)
        return data

    def pending_drafts(self, document_id: str | None = None) -> list:
        out = []
        for path in self.drafts.iterdir():
            if not path.is_dir() or is_link(path) or not DRAFT_ID.fullmatch(path.name):
                continue
            try:
                item = self.read_draft(path.name)
                doc_id = item['document_id']
                if document_id is not None and doc_id != document_id:
                    continue
                if doc_id != 'new':
                    self.project_path(doc_id)
                    if self.source_path(doc_id).read_bytes().decode('utf-8-sig') == item['markdown']:
                        continue
                out.append({
                    'draft_id': path.name,
                    'document_id': doc_id,
                    'template': item['template'],
                    'title': document_title(item['markdown']),
                    'updated': item.get('updated', ''),
                    'seq': item.get('seq', 0),
                })
            except (ValueError, TypeError, OSError, UnicodeError, KeyError, json.JSONDecodeError):
                continue
        out.sort(key=lambda d: d['updated'], reverse=True)
        return out if document_id is not None else out[:30]

    def recent(self) -> list:
        projects = []
        paths: list[tuple[str, Path | None]] = [('legacy', self.project)]
        with self.lock:
            reg_ids = list(self.registry.mapping)
            md_ids = list(self.markdown_files.mapping)
        reg_set = set(reg_ids)
        md_set = set(md_ids)
        for child in self.workspace.iterdir():
            if (
                child.is_dir()
                and not is_link(child)
                and DOC_ID.fullmatch(child.name)
                and child.name not in reg_set
            ):
                paths.append((child.name, child))
        for doc_id in (*reg_ids, *md_ids):
            try:
                paths.append((doc_id, self.project_path(doc_id)))
            except (ValueError, OSError):
                continue
        for doc_id, p in paths:
            if p is None:
                continue
            try:
                doc = self.source_path(doc_id)
                if doc is None or not doc.is_file() or is_link(doc):
                    continue
                meta = json.loads((p / 'meta.json').read_text(encoding='utf-8')) if (p / 'meta.json').is_file() else {}
                ws_info = report_workspace_info(p, self.workspace)
                if ws_info and meta.get('workspace_state') == 'archived':
                    continue
                if doc_id in md_set:
                    title = document_title(doc.read_text(encoding='utf-8-sig'))
                else:
                    title = meta.get('title') or document_title(doc.read_text(encoding='utf-8'))
                updated = meta.get('updated') or datetime.fromtimestamp(doc.stat().st_mtime, timezone.utc).isoformat()
                projects.append({
                    'id': doc_id,
                    'title': title,
                    'updated': updated,
                    'template': meta.get('template', 'engineering'),
                    'theme': meta.get('theme', 'engineering'),
                    'external_project': doc_id in reg_set,
                    'markdown_file': doc_id in md_set,
                    'report_workspace': ws_info,
                })
            except (OSError, UnicodeError, ValueError, TypeError, json.JSONDecodeError):
                continue
        projects.sort(key=lambda x: x['updated'], reverse=True)
        return projects[:15]


class Handler(BaseHTTPRequestHandler):
    server: StudioServer
    protocol_version = 'HTTP/1.1'

    def setup(self):
        super().setup()
        self._keep_alive_idle = False
        self._base_timeout = None

    def handle(self):
        self._base_timeout = self.connection.gettimeout()
        self.close_connection = True
        self.handle_one_request()
        while not self.close_connection and not getattr(self.server, '_shutting_down', False):
            self._keep_alive_idle = True
            try:
                self.connection.settimeout(KEEP_ALIVE_IDLE_SECONDS)
                self.handle_one_request()
            except (TimeoutError, ConnectionError, OSError):
                self.close_connection = True
                break

    def parse_request(self):
        ok = super().parse_request()
        if ok and self._keep_alive_idle:
            self._keep_alive_idle = False
            try:
                self.connection.settimeout(self._base_timeout)
            except OSError:
                pass
        return ok

    def log_message(self, fmt, *args):
        print('[local] ' + fmt % args)

    def log_error(self, fmt, *args):
        if self._keep_alive_idle and 'timed out' in (fmt % args if args else fmt):
            return
        super().log_error(fmt, *args)

    def _may_keep_alive(self) -> bool:
        if getattr(self.server, '_shutting_down', False):
            return False
        if self.request_version < 'HTTP/1.1':
            return self.headers.get('Connection', '').lower() == 'keep-alive'
        return self.headers.get('Connection', '').lower() != 'close'

    def bytes(
        self,
        data: bytes,
        typ: str,
        status: int = 200,
        filename: str | None = None,
        *,
        etag: str | None = None,
        keep_alive: bool = False,
    ):
        persist = keep_alive and self._may_keep_alive()
        self.close_connection = not persist
        self.send_response(status)
        self.send_header('Content-Type', typ)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-cache' if etag else 'no-store')
        if etag:
            self.send_header('ETag', etag)
        self.send_header('Connection', 'keep-alive' if persist else 'close')
        if persist:
            self.send_header('Keep-Alive', f'timeout={int(KEEP_ALIVE_IDLE_SECONDS + 1)}')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        if typ.startswith('image/svg+xml'):
            self.send_header('Content-Security-Policy', SVG_DOCUMENT_CSP)
        if filename:
            self.send_header('Content-Disposition', "attachment; filename*=UTF-8''" + quote(filename))
        self.end_headers()
        self.wfile.write(data)

    def resp(self, obj, status: int = 200):
        payload = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.bytes(payload, 'application/json; charset=utf-8', status)

    def fail(self, message: str, status: int = 400):
        payload: ApiError = {'ok': False, 'error': str(message)}
        self.resp(payload, status)

    def _check_request_origin(
        self,
        *,
        require_origin: bool = False,
        allow_referer: bool = False,
        action_header: str | None = None,
        exact_port: bool = False,
    ) -> bool:
        """Centralized localhost origin and explicit user-action header validator."""
        is_post = getattr(self, 'command', '') == 'POST'
        enforce_port = exact_port or is_post
        fetch_site = self.headers.get('Sec-Fetch-Site', '').lower()
        if fetch_site == 'cross-site' or (enforce_port and fetch_site and fetch_site != 'same-origin'):
            return False
        if action_header and self.headers.get(action_header) != 'user-action':
            return False
        host = self.headers.get('Host', '')
        host_pattern = r'(127\.0\.0\.1|localhost):\d+' if exact_port else r'(127\.0\.0\.1|localhost)(:\d+)?'
        if not re.fullmatch(host_pattern, host):
            return False
        server_port = getattr(self.server, 'server_port', None)
        if enforce_port and server_port is not None and ':' in host:
            if host.rsplit(':', 1)[1] != str(server_port):
                return False
        origin = self.headers.get('Origin') or (self.headers.get('Referer') if allow_referer else None)
        if not origin:
            return not require_origin
        try:
            parsed = urlsplit(origin)
            port = parsed.port
        except ValueError:
            return False
        if parsed.scheme != 'http' or parsed.username or parsed.password:
            return False
        if parsed.hostname not in ('127.0.0.1', 'localhost') or port is None:
            return False
        if ':' in host and parsed.netloc != host:
            return False
        if enforce_port and server_port is not None and port != server_port:
            return False
        return True

    def _origin_ok(self) -> bool:
        return self._check_request_origin()

    def _picker_origin_ok(self) -> bool:
        return self._check_request_origin(require_origin=True, action_header='X-HRS-Project-Action', exact_port=True)

    def _reader_action_ok(self) -> bool:
        return self._check_request_origin(require_origin=True, action_header='X-HRS-Reader-Action', exact_port=True)

    def _asset_housekeeping_origin_ok(self) -> bool:
        return self._check_request_origin(
            require_origin=True,
            allow_referer=True,
            action_header='X-HRS-Asset-Action',
            exact_port=True,
        )

    def _native_origin_ok(self) -> bool:
        return self._check_request_origin(
            require_origin=True,
            allow_referer=True,
            action_header='X-Report-Studio-Clipboard',
            exact_port=True,
        )

    @property
    def domain(self) -> StudioWorkspaceDomain:
        return self.server.domain

    def authorize(self, scope: str) -> bool:
        scopes = {
            'picker': self._picker_origin_ok,
            'reader': self._reader_action_ok,
            'asset-housekeeping': self._asset_housekeeping_origin_ok,
            'native': self._native_origin_ok,
        }
        checker = scopes.get(scope)
        if checker is None:
            raise ValueError('未知授权范围：' + str(scope))
        return checker()

    def query_params(self) -> dict[str, list[str]]:
        return parse_qs(urlsplit(self.path).query)

    def send_json(self, obj, status: int = 200) -> None:
        self.resp(obj, status)

    def send_error_json(self, message: str, status: int = 400) -> None:
        self.fail(message, status)

    def send_bytes(self, data: bytes, mime: str, status: int = 200, filename: str | None = None) -> None:
        self.bytes(data, mime, status, filename=filename)

    def _docid(self, req: dict | None = None) -> str:
        return self.domain.doc_id(req, self.query_params() if req is None else None)

    def _template(self, req: dict | None = None) -> str:
        return self.domain.template(req, self.query_params() if req is None else None)

    def _graphic_dir(self, req: dict, *, create: bool = True, missing: str = '新报告插图必须关联恢复草稿') -> Path:
        doc_id = self._docid(req)
        folder = self.server.project_path(doc_id)
        if req.get('draft_id'):
            did = self.domain.draft_id(req)
            self.domain.verify_draft_owner(did, doc_id)
            target = self.server.draft_path(did) / 'assets'
        else:
            if folder is None:
                raise ValueError(missing)
            target = folder / 'assets'
        if is_link(target):
            raise ValueError('assets 目录不能是链接')
        if create:
            target.mkdir(parents=True, exist_ok=True)
        return target

    # --- Drafts, saves, uploads, clipboard & link actions ---
    def _write_draft(self, req: dict):
        did = self.domain.draft_id(req)
        doc_id = self._docid(req)
        markdown = req.get('markdown')
        seq = req.get('seq')
        template = self._template(req)
        template_info(template)
        if not isinstance(markdown, str) or len(markdown.encode('utf-8')) > 10 * 1024 * 1024:
            raise ValueError('草稿正文必须是不超过 10 MB 的字符串')
        if type(seq) is not int or not (1 <= seq <= 2147483647):
            raise ValueError('草稿版本号无效')
        base = req.get('base_revision')
        if not isinstance(base, str) or not re.fullmatch('[a-f0-9]{64}', base):
            raise ValueError('原正式版本绑定无效')
        # Parsing depends on the submitted text only. Keep ownership, sequence
        # ordering and the actual file change in one critical section.
        ir = analyze_report_contract(markdown)
        with self.server.lock:
            self.server.project_path(doc_id)
            result = self._commit_draft(req, did, doc_id, template, base, markdown, seq, ir)
        return self.resp(result)

    def _commit_draft(self, req, did, doc_id, template, base, markdown, seq, ir) -> DraftResponse:
        folder = self.server.draft_path(did)
        previous = self.domain.verify_draft_owner(did, doc_id)
        if previous and seq <= previous['seq']:
            reply: DraftResponse = {
                'ok': True,
                'accepted': False,
                'seq': previous['seq'],
                'markdown_sha256': digest(previous['markdown'].encode('utf-8')),
            }
            return reply
        profile = normalize_profile(req.get('render_profile', (previous or {}).get('render_profile')))
        stamps = self.domain.timestamp_request(req, markdown, previous=previous, ir=ir)
        folder.mkdir(exist_ok=True)
        write_json(folder / 'state.json', {
            'format': 'html-report-studio-draft-v1',
            'draft_id': did,
            'document_id': doc_id,
            'template': template,
            'base_revision': base,
            'seq': seq,
            'render_profile': profile,
            'render_options': normalize_options(req.get('render_options', (previous or {}).get('render_options'))),
            'color_theme': normalize_color_theme(req.get('color_theme', (previous or {}).get('color_theme'))),
            'block_timestamps': stamps,
            'markdown': markdown,
            'updated': datetime.now(timezone.utc).isoformat(),
        })
        return {
            'ok': True,
            'accepted': True,
            'seq': seq,
            'markdown_sha256': digest(markdown.encode('utf-8')),
            'block_timestamps': stamps,
        }

    def _save_followups(self, p: Path, doc_id: str, text: str, template: str, theme: str, req: dict) -> list[str]:
        warnings: list[str] = []
        try:
            with report_lock(p):
                if self.server.source_path(doc_id).read_bytes().decode('utf-8-sig') != text:
                    raise ValueError('正文在提交后再次变化，保留较新的元数据')
                self.domain.store_meta(
                    p,
                    doc_id,
                    text,
                    template,
                    theme,
                    req.get('render_profile'),
                    req.get('render_options'),
                    req.get('color_theme'),
                    req.get('_block_timestamps'),
                )
        except (OSError, ValueError) as error:
            warnings.append('正文已保存，显示设置更新未完成：' + str(error))
        if req.get('draft_id'):
            try:
                self.domain.clear_draft(req['draft_id'])
            except OSError as error:
                warnings.append('正文已保存，旧恢复草稿清理未完成：' + str(error))
        return warnings

    def _object_clipboard_context(self, req: dict):
        if not self._native_origin_ok():
            raise ValueError('对象剪贴板需要当前编辑器主动操作')
        doc_id = self._docid(req)
        folder = self.server.project_path(doc_id)
        did = self.domain.draft_id(req)
        self.domain.verify_draft_owner(did, doc_id)
        roots = [self.server.draft_path(did) / 'assets', folder / 'assets' if folder else None]
        key = str(folder.resolve()).casefold() if folder else 'draft:' + did
        return folder, roots, key

    def objects_copy(self, req: dict):
        from object_clipboard import copy_bundle
        folder, roots, key = self._object_clipboard_context(req)
        bundle = copy_bundle(req.get('markdown'), roots, key, req.get('operation'), folder)
        return self.resp({'ok': True, 'bundle': bundle})

    def objects_paste(self, req: dict):
        from object_clipboard import paste_bundle
        folder, roots, key = self._object_clipboard_context(req)
        result = paste_bundle(
            req.get('bundle'),
            req.get('target_markdown'),
            roots,
            key,
            check_image,
            req.get('local_files'),
            folder,
        )
        if self._docid(req) in self.server.markdown_files.mapping:
            from markdown_file import require_text_only
            require_text_only(result['markdown'])
            if result['assets']:
                raise ValueError('粘贴附件前请先另存为 HRS 工程')
        target = self._graphic_dir(req)
        for name, data in result.pop('assets').items():
            path = asset_file(target, name)
            if not path.exists():
                atomic_write(path, data)
            elif path.read_bytes() != data:
                raise ValueError('粘贴期间暂存附件发生冲突')
        return self.resp({'ok': True, **result})

    def _store_clipboard_graphic(self, req: dict, graphic: ClipboardGraphic):
        def commit_dir() -> Path:
            with self.server.lock:
                return self._graphic_dir(req)

        return self.resp(studio_uploads.store_clipboard_graphic(graphic, commit_dir, check_image_fn=check_image))

    def paste_native_clipboard(self, req: dict):
        if not self._native_origin_ok():
            return self.fail('剪贴板接口仅接受当前编辑器的显式粘贴操作', 403)
        if not native_clipboard_available():
            return self.fail('Windows 原生图形剪贴板仅在 Windows 便携版可用', 404)
        graphic = studio_uploads.read_clipboard_graphic_payload()
        if graphic is None:
            return self.fail('剪贴板中没有可读取的 EMF/PNG/DIB 图形', 404)
        return self._store_clipboard_graphic(req, graphic)

    def paste_native_document(self, req: dict):
        if not self._native_origin_ok():
            return self.fail('剪贴板接口仅接受当前编辑器的显式粘贴操作', 403)
        if set(req) - {'text'}:
            raise ValueError('剪贴板接口不接受文件路径或其他参数')
        if not native_clipboard_available():
            if req.get('text') is None:
                return self.resp({'ok': True, 'available': False})
            return self.fail('读取本地 Word 图片需要 Windows 剪贴板', 404)
        from clipboard_document import read_document
        prepared = read_document(req.get('text'), check_image, self.server.word_export.clipboard_math)
        return self.resp({'ok': True, 'available': prepared is not None, **(prepared or {})})

    def upload(self, req: dict):
        self._graphic_dir(req, create=False, missing='先保存新文档，再导入图片')

        def commit_files(files: list[tuple[str, bytes]]) -> None:
            with self.server.lock:
                target_assets = self._graphic_dir(req, missing='先保存新文档，再导入图片')
                for filename, blob in files:
                    atomic_write(target_assets / filename, blob)

        def commit_dir() -> Path:
            with self.server.lock:
                return self._graphic_dir(req, missing='先保存新文档，再导入图片')

        return self.resp(studio_uploads.process_upload(req, commit_files, commit_dir, check_image_fn=check_image))

    def import_draft(self, req: dict):
        did = self.domain.draft_id(req)
        if self._docid(req) != 'new':
            raise ValueError('导入草稿只能创建独立的新文档')
        payload = studio_uploads.create_imported_draft(
            req,
            did,
            self.server.draft_path(did),
            self._template(req),
            check_image_fn=check_image,
        )
        return self.resp(payload)

    def import_report(self, req: dict):
        text = req.get('markdown')
        assets = req.get('assets', {})
        if not isinstance(text, str) or len(text.encode('utf-8')) > 10 * 1024 * 1024:
            raise ValueError('导入 Markdown 过大')
        if not isinstance(assets, dict) or len(assets) > 100:
            raise ValueError('附件清单无效或过多')
        ir = analyze_report_contract(text)
        invalid = [d for d in ir['diagnostics'] if d['severity'] == 'error']
        if invalid:
            raise ValueError('工程文档结构错误：' + invalid[0]['message'])
        doc_id = self._docid(req)
        p, old, template, theme = self.domain.context(doc_id, self._template(req))
        if p is None and self.server.require_project_location:
            raise ValueError('导入为新报告时请先在编辑器中新建并选择独立工程文件夹')
        self.domain.verify_revision(req, old)
        prepared = studio_uploads.prepare_imported_assets(assets, p, check_image_fn=check_image)
        if p is None:
            p, doc_id = self.domain.create_with_assets(text, template, theme, prepared)
        else:
            for name, data in prepared.items():
                dest = asset_file(p / 'assets', name)
                if not dest.exists():
                    atomic_write(dest, data)
            new = text.encode('utf-8')
            if new != old:
                backup_report(p)
                atomic_write(p / 'report.md', new)
            self.domain.store_meta(p, doc_id, text, template, theme)
        return self.resp({
            'ok': True,
            'document_id': doc_id,
            'revision': digest(text.encode('utf-8')),
            'assets_imported': len(prepared),
            'title': document_title(text),
        })

    def open_local_link(self, req: dict):
        if not self._picker_origin_ok():
            return self.fail('仅接受当前编辑器的显式文件链接点击', 403)
        from local_links import open_target, resolve_target
        doc_id = self._docid(req)
        base = (
            self.server.markdown_files.source(doc_id).parent
            if doc_id in self.server.markdown_files.mapping
            else self.server.project_path(doc_id)
        )
        target = resolve_target(req.get('href'), base)
        open_target(target)
        return self.resp({
            'ok': True,
            'opened_by': 'system-default-application',
            'kind': 'folder' if target.is_dir() else 'file',
        })

    def open_external_link(self, req: dict):
        if not self._check_request_origin(
            require_origin=True,
            allow_referer=True,
            action_header='X-HRS-External-Link',
            exact_port=True,
        ):
            return self.fail('仅接受当前编辑器的显式外链点击', 403)
        url = req.get('url')
        if not isinstance(url, str) or not (1 <= len(url) <= 8192) or re.search(r'[\x00-\x20\x7f-\x9f]', url):
            raise ValueError('外链 URL 无效')
        parsed = urlsplit(url)
        if parsed.scheme.lower() not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError('外链仅允许无登录信息的 HTTP / HTTPS 地址')
        if os.name == 'nt':
            os.startfile(url)
        elif not webbrowser.open(url, new=2):
            raise RuntimeError('系统浏览器未能启动')
        return self.resp({'ok': True, 'opened_by': 'system-default-browser'})

    def validate(self, req: dict):
        ir = analyze_report_contract(req.get('markdown'))
        diagnostics = output_checks(ir, normalize_profile(req.get('render_profile'))) + ir['diagnostics']
        valid = project_contract(ir)['sourceContractValid'] and not any(d['severity'] == 'error' for d in diagnostics)
        return self.resp({
            'ok': True,
            'valid': False,
            'source_contract_valid': valid,
            'safeToCompile': False,
            'output_blockers': sorted(BLOCKED_DIAGNOSTICS),
            'preflight': {
                'scope': 'source-contract',
                'complete': False,
                'next': 'hrs check SOURCE --render-profile engineering',
            },
            'schema': ir['schema'],
            'diagnostics': diagnostics,
            'stats': ir['stats'],
            'object_count': len(ir['objects']['ids']),
            'references': ir['references'],
            'offset_unit': ir['offset_unit'],
            'source_snapshot': ir['source_snapshot'],
        })

    def set_render_profile(self, req: dict):
        profile = normalize_profile(req.get('render_profile'))
        doc_id = self._docid(req)
        folder, raw, template, theme = self.domain.context(doc_id, self._template(req))
        self.domain.verify_revision(req, raw)
        options = normalize_options(req.get('render_options', read_options(folder)))
        color = normalize_color_theme(req.get('color_theme', read_color_theme(folder)))
        if folder is not None:
            self.domain.store_meta(folder, doc_id, raw.decode('utf-8-sig'), template, theme, profile, options, color)
        return self.resp({
            'ok': True,
            'render_profile': profile,
            'render_options': options,
            'color_theme': color,
            'revision': digest(raw),
        })

    def save(self, req: dict):
        text = req.get('markdown')
        if 'render_profile' in req:
            normalize_profile(req['render_profile'])
        if 'render_options' in req:
            normalize_options(req['render_options'])
        if 'color_theme' in req:
            normalize_color_theme(req['color_theme'])
        if not isinstance(text, str) or len(text.encode('utf-8')) > 10 * 1024 * 1024:
            raise ValueError('正文必须为不超过 10 MB 的字符串')
        ir = analyze_report_contract(text)
        doc_id = self._docid(req)
        did = self.domain.draft_id(req) if req.get('draft_id') else None
        # Derive timestamps from one snapshot, outside the shared writer lock.
        # Check both inputs again before copying assets or consuming a picker.
        with self.server.lock:
            context = self.domain.context(doc_id, self._template(req))
            previous = self.domain.verify_draft_owner(did, doc_id) if did else None
        self.domain.verify_revision(req, context[1])
        stamps = self.domain.timestamp_request(req, text, previous, ir, source=context[:2])
        with self.server.lock:
            current = self.domain.context(doc_id, self._template(req))
            if current != context:
                self.domain.verify_revision(req, current[1])
                raise StudioActionError('文档位置或模板已经变化，请重新载入', status=409)
            if did and self.domain.verify_draft_owner(did, doc_id) != previous:
                raise StudioActionError('草稿已更新，请确认最新内容后重新保存', status=409)
            result = self._commit_save(req, doc_id, text, ir, stamps, current, did)
        return self.resp(result)

    def _commit_save(self, req, doc_id, text, ir, stamps, context, did) -> SaveResponse:
        invalid = [d for d in ir['diagnostics'] if d['severity'] == 'error']
        p, old, template, theme = context
        is_file = doc_id in self.server.markdown_files.mapping
        if invalid and not is_file and not report_workspace_info(p, self.server.workspace):
            raise ValueError('工程文档结构错误：' + invalid[0]['message'])
        req['_block_timestamps'] = stamps
        commit_warnings: list[str] = []
        if is_file:
            source_path = str(self.server.source_path(doc_id))
            try:
                raw = self.server.markdown_files.save(doc_id, text, digest(old), warnings=commit_warnings)
            except ValueError as exc:
                if str(exc).startswith(('STALE_SNAPSHOT', 'WRITE_BUSY')):
                    raise StudioActionError(str(exc), status=409) from exc
                raise
            text = raw.decode('utf-8-sig')
            if stamps['source_sha256'] != digest(text.encode('utf-8')):
                stamps = block_times.advance(req['markdown'], text, stamps)
                req['_block_timestamps'] = stamps
            warnings = self._save_followups(p, doc_id, text, template, theme, req)
            reply: SaveResponse = {
                'ok': True,
                'document_id': doc_id,
                'revision': digest(raw),
                'saved': raw != old,
                'title': document_title(text),
                'theme': theme,
                'markdown_file': source_path,
                'markdown': text,
                'warnings': commit_warnings + warnings,
                'block_timestamps': stamps,
            }
            return reply
        assets: dict[str, bytes] = {}
        if did:
            draft_assets = self.server.draft_path(did) / 'assets'
            assets = studio_uploads.asset_preflight(draft_assets, ir['assets'], p, check_image_fn=check_image)
            assets = studio_uploads.retain_draft_assets(draft_assets, p, assets, check_image_fn=check_image)
        raw = text.encode('utf-8')
        if p is None:
            target = None
            if req.get('selection_token'):
                target = self.server.registry.consume_selection(req['selection_token'], 'create', 'new')
            elif self.server.require_project_location:
                raise ValueError('首次正式保存必须选择独立工程文件夹')
            p, doc_id = self.domain.create_with_assets(text, template, theme, assets, target)
            updated = True
        else:
            for name, data in assets.items():
                target = p / 'assets' / name
                if not target.exists():
                    atomic_write(target, data)
            updated = raw != old
            if updated:
                try:
                    commit_report(p, raw, digest(old), warnings=commit_warnings, timestamp_snapshot=stamps)
                except ValueError as error:
                    if str(error).startswith(('STALE_SNAPSHOT', 'WRITE_BUSY')):
                        raise StudioActionError(str(error), status=409) from error
                    raise
        warnings = self._save_followups(p, doc_id, text, template, theme, req)
        return {
            'ok': True,
            'document_id': doc_id,
            'revision': digest(raw),
            'saved': updated,
            'title': document_title(text),
            'theme': theme,
            'warnings': commit_warnings + warnings,
            'block_timestamps': stamps,
        }

    # --- GET handlers ---
    def _get_asset(self, rel_name: str):
        name = clean_asset_name(rel_name)
        doc_id = self._docid()
        if self.server.has_markdown_file(doc_id):
            return self.fail('直接编辑 Markdown 不读取附件；请先转为 HRS 工程', 409)
        folder = self.server.project_path(doc_id)
        requested_draft = self.query_params().get('draft_id', [None])[0]
        if requested_draft:
            draft_dir = self.server.draft_path(requested_draft)
            self.domain.verify_draft_owner(requested_draft, doc_id)
            image = asset_file(draft_dir / 'assets', name)
            if image.is_file() and not is_link(image):
                return self.bytes(image.read_bytes(), ALLOWED_ASSET[image.suffix.lower()])
        if folder is None:
            return self.fail('图片尚未暂存', 404)
        image = asset_file(folder / 'assets', name)
        if not image.is_file() or is_link(image):
            return self.fail('图片不存在', 404)
        return self.bytes(image.read_bytes(), ALLOWED_ASSET[image.suffix.lower()])

    def _get_health(self):
        return self.resp({
            'ok': True,
            'version': VERSION,
            'package_revision': PACKAGE_REVISION,
            'release': RELEASE,
            'offline': True,
            'pdf_browser_found': bool(os.environ.get('HRS_DESKTOP_BRIDGE') or pick_browser()),
            'portable': bool(getattr(getattr(self.server, 'portable_lifecycle', None), 'enabled', False)),
            'portable_instance': getattr(self.server, 'portable_instance', None),
            'app_manifest_sha256': APP_MANIFEST_SHA256,
            'desktop': bool(os.environ.get('HRS_DESKTOP_BRIDGE')),
        })

    def _get_doc(self):
        doc_id = self._docid()
        with self.server.lock:
            folder, raw, template, theme = self.domain.context(doc_id, self._template())
            file_path = (
                self.server.markdown_files.source(doc_id)
                if doc_id in self.server.markdown_files.mapping
                else None
            )
            is_external = doc_id in self.server.registry.mapping
        decoded = raw.decode('utf-8-sig')
        project_label = (
            'Markdown · ' + file_path.name
            if file_path
            else '新建 · ' + TEMPLATES[template]['label']
            if folder is None
            else document_title(decoded)
        )
        default_profile = 'engineering' if folder is None and template == 'engineering' else None
        render_opts = (
            read_options(folder)
            if folder is not None
            else new_options('engineering' if template == 'engineering' else 'free')
        )
        return self.resp({
            'ok': True,
            'document_id': doc_id,
            'markdown': decoded,
            'revision': digest(raw),
            'title': document_title(decoded),
            'project': project_label,
            'template': template,
            'theme': theme,
            'render_profile': read_profile(folder, default_profile),
            'render_options': render_opts,
            'color_theme': read_color_theme(folder),
            'block_timestamps': block_times.load(folder, decoded, fresh=folder is None),
            'project_path': str(folder) if folder else None,
            'markdown_file': str(file_path) if file_path else None,
            'external_project': is_external,
            'report_workspace': report_workspace_info(folder, self.server.workspace),
            'word_notices': load_word_notices(folder, raw),
        })

    def _get_download(self, route: str):
        doc_id = self._docid()
        folder = self.server.project_path(doc_id)
        if folder is None:
            return self.fail('请先保存报告', 409)
        ext = 'pdf' if route == '/api/download-pdf' else 'html'
        target = self.server.output_path(doc_id, folder) / ('报告_单文件.' + ext)
        if not target.is_file() or is_link(target):
            return self.fail('请先生成' + ext.upper(), 404)
        typ = 'application/pdf' if ext == 'pdf' else 'text/html; charset=utf-8'
        return self.bytes(target.read_bytes(), typ, filename=(target.name if route != '/api/print' else None))

    def do_GET(self):
        if not self._origin_ok():
            return self.fail('仅允许本机访问', 403)
        p = unquote(urlsplit(self.path).path)
        try:
            if p in ('/', '/index.html'):
                return self.static('index.html')
            if p.startswith('/web/'):
                return self.static(p[len('/web/'):])
            if p.startswith('/docs/'):
                return self.static(p[len('/docs/'):], DOCS_RESOLVED, _DOC_STATIC_EXTS)
            if p == '/工程报告源格式_v1_规范.md':
                p = '/' + SOURCE_SPEC
            if p in ('/README.md', '/CHANGELOG.md', '/' + SOURCE_SPEC):
                return self.static(p[1:], HERE_RESOLVED, {'.md'})
            if p.startswith('/assets/'):
                return self._get_asset(p[len('/assets/'):])
            if p in ('/api/download', '/api/download-pdf', '/api/print'):
                return self._get_download(p)
            if p == '/api/readpack/document':
                return studio_projects.readpack_document(self)
            if p == '/api/readpack/file':
                return studio_projects.readpack_file(self, check_image_fn=check_image)
            if p == '/api/health':
                return self._get_health()
            if p == '/api/templates':
                templates = [
                    dict(id=k, label=v['label'], description=v['description'], theme=v['theme'])
                    for k, v in TEMPLATES.items()
                ]
                return self.resp({'ok': True, 'templates': templates})
            if p == '/api/recent':
                with self.server.lock:
                    recovery = [issue for index in (self.server.registry, self.server.markdown_files)
                                if (issue := index.recovery())]
                return self.resp({'ok': True, 'documents': self.server.recent(), 'recovery': recovery})
            if p == '/api/drafts':
                doc_filter = self.query_params().get('document_id', [None])[0]
                return self.resp({'ok': True, 'drafts': self.server.pending_drafts(doc_filter)})
            if p == '/api/draft':
                draft = self.server.read_draft(self.query_params().get('draft_id', [''])[0])
                return self.resp({
                    'ok': True,
                    'draft': draft,
                    'markdown_sha256': digest(draft['markdown'].encode('utf-8')),
                })
            if p == '/api/doc':
                return self._get_doc()
            return self.fail('页面不存在', 404)
        except StudioActionError as exc:
            return self.resp(exc.payload, exc.status) if exc.payload is not None else self.fail(str(exc), exc.status)
        except (ValueError, TypeError, UnicodeError) as exc:
            return self.fail(str(exc), 400)

    def static(self, name: str, root: Path = WEB_RESOLVED, allowed_extensions=None):
        resolved_root = root if root in (WEB_RESOLVED, DOCS_RESOLVED, HERE_RESOLVED) else root.resolve()
        dest = (resolved_root / name).resolve()
        if (
            not dest.is_relative_to(resolved_root)
            or (allowed_extensions is not None and dest.suffix.lower() not in allowed_extensions)
        ):
            return self.fail('资源不存在', 404)
        cached = self.server.read_static_cached(dest)
        if cached is None:
            return self.fail('资源不存在', 404)
        raw, etag = cached
        if self.headers.get('If-None-Match') == etag:
            persist = self._may_keep_alive()
            self.close_connection = not persist
            self.send_response(304)
            self.send_header('ETag', etag)
            self.send_header('Cache-Control', 'no-cache')
            self.send_header('Connection', 'keep-alive' if persist else 'close')
            if persist:
                self.send_header('Keep-Alive', f'timeout={int(KEEP_ALIVE_IDLE_SECONDS + 1)}')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.end_headers()
            return None
        typ = _STATIC_MIME_TYPES.get(dest.suffix.lower(), 'application/octet-stream')
        return self.bytes(raw, typ, etag=etag, keep_alive=True)

    # --- POST dispatch ---
    def _post_open_export_folder(self, req: dict):
        if not self._picker_origin_ok():
            return self.fail('仅接受当前编辑器的打开文件夹操作', 403)
        self.server.word_export.open_result(req.get('result_token'), folder=True)
        return self.resp({'ok': True})

    def _post_clipboard_math(self, req: dict):
        if not self._native_origin_ok():
            return self.fail('仅允许显式同源公式转换', 403)
        return self.resp({'ok': True, 'formulas': self.server.word_export.clipboard_math(req.get('formulas'))})

    def _post_text_snippets(self, req: dict):
        from text_snippets import read, write
        if not self._native_origin_ok():
            return self.fail('仅接受当前编辑器片段操作', 403)
        return self.resp(
            write(self.server.workspace, req['snippets'], req.get('revision'))
            if 'snippets' in req
            else read(self.server.workspace)
        )

    def _post_draft_discard(self, req: dict):
        did = self.domain.draft_id(req)
        if 'document_id' in req:
            self.domain.verify_draft_owner(did, self._docid(req))
        self.domain.clear_draft(did)
        return self.resp({'ok': True})

    def _dispatch_unlocked_post(self, p: str, req: dict) -> bool:
        if p.startswith('/api/markdown-file/'):
            studio_projects.handle_markdown_file_action(self, p.rsplit('/', 1)[1], req)
            return True
        if p.startswith('/api/import/word/'):
            studio_projects.handle_word_import_action(self, p.rsplit('/', 1)[1], req, pick_import_fn=pick_import_file)
            return True
        if p.startswith('/api/word/'):
            studio_exports.handle_word_export(
                self,
                p,
                req,
                pick_parent_fn=pick_project_parent,
                pick_import_fn=pick_import_file,
                check_image_fn=check_image,
            )
            return True
        routes = {
            '/api/save': self.save,
            '/api/draft': self._write_draft,
            '/api/external/open': self.open_external_link,
            '/api/local-link/open': self.open_local_link,
            '/api/readpack/open-zip': lambda r: studio_projects.readpack_open_zip(self, r),
            '/api/readpack/open-folder': lambda _r: studio_projects.readpack_open_folder(self, pick_parent_fn=pick_project_parent),
            '/api/readpack/close': lambda r: studio_projects.readpack_close(self, r),
            '/api/project/pick': lambda r: studio_projects.project_pick(self, r, pick_parent_fn=pick_project_parent),
            '/api/project/open': lambda _r: studio_projects.project_open(self, pick_parent_fn=pick_project_parent),
            '/api/import/local-file': lambda r: studio_projects.import_local_file(
                self, r, pick_import_fn=pick_import_file, check_image_fn=check_image
            ),
            '/api/export/open-folder': self._post_open_export_folder,
            '/api/report-workspace': lambda r: studio_exports.handle_report_workspace(self, r, check_image_fn=check_image),
            '/api/validate': self.validate,
            '/api/document-history': lambda r: self.resp(inspect_document(self.server, self._docid(r), r)),
            '/api/pdf-snapshot': lambda r: studio_exports.pdf_snapshot(self, r, audit_fn=audit_export, render_pdf_fn=render_pdf),
            '/api/pdf/store': lambda r: studio_exports.store_pdf_export(
                self, r, audit_fn=audit_export, render_pdf_fn=render_pdf, check_image_fn=check_image
            ),
            '/api/pdf': lambda r: studio_exports.legacy_export_pdf(self, r, audit_fn=audit_export, render_pdf_fn=render_pdf),
            '/api/upload': self.upload,
            '/api/clipboard/paste': self.paste_native_clipboard,
            '/api/clipboard/document': self.paste_native_document,
            '/api/clipboard/math': self._post_clipboard_math,
        }
        handler = routes.get(p)
        if handler is None:
            return False
        handler(req)
        return True

    def _restore_locations(self, req: dict):
        if not self._picker_origin_ok():
            return self.fail('请在当前窗口确认恢复', 403)
        indexes = {'projects': self.server.registry, 'files': self.server.markdown_files}
        index = indexes.get(req.get('kind'))
        if index is None:
            raise ValueError('位置索引类型无效')
        index.restore()
        return self.resp({'ok': True})

    def _dispatch_locked_post(self, p: str, req: dict) -> bool:
        if p.startswith('/api/export/modules/'):
            studio_exports.handle_module_exports(
                self, p.rsplit('/', 1)[1], req, audit_fn=audit_export, check_image_fn=check_image
            )
            return True
        routes = {
            '/api/locations/restore': self._restore_locations,
            '/api/text-snippets': self._post_text_snippets,
            '/api/project/migrate': lambda r: studio_projects.project_migrate(self, r),
            '/api/export/store': lambda r: studio_exports.store_html_export(
                self, r, audit_fn=audit_export, check_image_fn=check_image
            ),
            '/api/project/assets/scan': lambda r: studio_projects.assets_housekeeping_scan(self, r),
            '/api/project/assets/trash': lambda r: studio_projects.assets_housekeeping_trash(self, r),
            '/api/project/assets/restore': lambda r: studio_projects.assets_housekeeping_restore(self, r),
            '/api/project/assets/purge': lambda r: studio_projects.assets_housekeeping_purge(self, r),
            '/api/export-preflight': lambda r: studio_exports.export_preflight(self, r, check_image_fn=check_image),
            '/api/export-verify': lambda r: studio_exports.export_verify(self, r, check_image_fn=check_image),
            '/api/render-profile': self.set_render_profile,
            '/api/objects/copy': self.objects_copy,
            '/api/objects/paste': self.objects_paste,
            '/api/draft-discard': self._post_draft_discard,
            '/api/draft-import': self.import_draft,
            '/api/export': lambda r: studio_exports.legacy_export_html(self, r, audit_fn=audit_export),
            '/api/import': self.import_report,
        }
        handler = routes.get(p)
        if handler is None:
            return False
        handler(req)
        return True

    def do_POST(self):
        if not self._origin_ok():
            return self.fail('仅允许本机访问', 403)
        if not self.headers.get('Content-Type', '').startswith('application/json'):
            return self.fail('仅接受 JSON', 415)
        try:
            count = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            return self.fail('Content-Length 无效', 400)
        if not (0 < count <= LIMIT_JSON):
            return self.fail('请求体为空或过大', 413)
        try:
            req = json.loads(self.rfile.read(count))
            if not isinstance(req, dict):
                raise ValueError('请求必须是 JSON 对象')
            p = urlsplit(self.path).path
            if p.startswith('/api/markdown-file/'):
                return studio_projects.handle_markdown_file_action(self, p.rsplit('/', 1)[1], req)
            if self.server.has_markdown_file(self._docid(req)) and (
                p in _PROJECT_ONLY_ROUTES or p.startswith('/api/project/assets/')
            ):
                return self.fail('此操作需要附件或工程状态，请先另存为 HRS 工程；原 Markdown 保留', 409)
            if self._dispatch_unlocked_post(p, req):
                return None
            with self.server.lock:
                if self._dispatch_locked_post(p, req):
                    return None
                return self.fail('接口不存在', 404)
        except StudioActionError as exc:
            return self.resp(exc.payload, exc.status) if exc.payload is not None else self.fail(str(exc), exc.status)
        except (ValueError, TypeError, UnicodeError) as exc:
            return self.fail(str(exc), 400)
        except RuntimeError as exc:
            return self.fail(str(exc), 409)
        except Exception as exc:
            print('[ERROR]', repr(exc))
            return self.fail('服务端操作失败：' + type(exc).__name__, 500)


def main():
    parser = argparse.ArgumentParser(description='本地 HTML/Markdown 报告编辑器（仅监听 127.0.0.1）')
    parser.add_argument('--project', type=Path, default=DEFAULT, help='兼容 v0.1 旧项目路径；在“最近打开”中访问')
    parser.add_argument('--workspace', type=Path, default=None, help='新建报告存储根目录（默认 projects/）')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    server = StudioServer(('127.0.0.1', args.port), args.project, args.workspace, require_project_location=True)
    url = f'http://127.0.0.1:{server.server_port}'
    print(f'HTML Report Studio {RELEASE} | 完全本地运行')
    print('新建项目目录：', server.workspace)
    print('旧版项目目录：', server.project)
    print('浏览器地址：', url)
    print('按 Ctrl+C 退出')
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\n已停止')
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
