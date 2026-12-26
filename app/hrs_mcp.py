"""Zero-dependency STDIO MCP server (`hrs mcp`) for HTML Report Studio.

Implements Model Context Protocol (JSON-RPC 2.0 over STDIO, auto-detecting both
newline-delimited JSON-RPC `2024-11-05`/`2025-03-26` and `Content-Length` framed
messages) using only the Python standard library. No model API client is included,
and `hrs_plan` (dry-run) remains strictly separate from `hrs_apply` (commit).
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time
from typing import Any

APP = Path(__file__).resolve().parent
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

SUPPORTED_PROTOCOL_VERSIONS = ('2025-03-26', '2024-11-05')
DEFAULT_PROTOCOL_VERSION = '2024-11-05'
MAX_FRAME_BYTES = 16 * 1024 * 1024
MAX_HEADER_LINES = 64


def _check_allowed_root(path: Path, *, label: str) -> Path:
    from project_workspace import is_link
    if is_link(path):
        raise ValueError(f'{label} cannot be a symlink or junction: {path}')
    if path.parent.exists() and is_link(path.parent):
        raise ValueError(f'{label} parent cannot be a symlink or junction: {path.parent}')
    allowed_raw = os.environ.get('HRS_MCP_ALLOWED_ROOTS', '').strip()
    if allowed_raw:
        resolved = path.resolve()
        roots = [Path(entry).resolve() for entry in allowed_raw.split(os.pathsep) if entry.strip()]
        if roots and not any(resolved.is_relative_to(root) for root in roots):
            raise ValueError(f'{label} is outside HRS_MCP_ALLOWED_ROOTS: {path}')
    return path


TOOLS: list[dict[str, Any]] = [
    {
        'name': 'hrs_capabilities',
        'description': 'Inspect HRS release version, available CLI commands, and local Word Bridge readiness.',
        'annotations': {'readOnlyHint': True},
        'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
    },
    {
        'name': 'hrs_schema',
        'description': 'Return canonical HRS Markdown/JSON templates and rules for figures, tables, image groups, equations, units, and cross-references.',
        'annotations': {'readOnlyHint': True},
        'inputSchema': {
            'type': 'object',
            'properties': {
                'kind': {
                    'type': 'string',
                    'enum': ['all', 'figure', 'mermaid', 'image-group', 'table', 'pipe-table', 'equation', 'references', 'units'],
                    'default': 'all',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'hrs_init',
        'description': 'Initialize a new HRS project directory (`report.md`, `assets/`, `meta.json`) in an empty or new folder.',
        'annotations': {'readOnlyHint': False, 'destructiveHint': False},
        'inputSchema': {
            'type': 'object',
            'properties': {
                'project_dir': {'type': 'string', 'description': 'Path to new empty directory'},
                'title': {'type': 'string', 'default': '工程技术报告'},
                'profile': {'type': 'string', 'enum': ['engineering', 'free'], 'default': 'engineering'},
                'theme': {'type': 'string', 'default': 'blue'},
                'show_equation_numbers': {'type': 'boolean', 'default': False},
            },
            'required': ['project_dir'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'hrs_read',
        'description': 'Read-only structural inspection of an HRS project or report.md (`summary`, `sections`, `get-section`, `outline`, `objects`, `references`, `diagnostics`, `get`, `get-block`). For get-section choose exactly one of section, id or section_index. Return only that subtree.',
        'annotations': {'readOnlyHint': True},
        'inputSchema': {
            'type': 'object',
            'properties': {
                'source': {'type': 'string', 'description': 'HRS project folder or report.md path'},
                'action': {
                    'type': 'string',
                    'enum': ['summary', 'sections', 'get-section', 'outline', 'objects', 'references', 'diagnostics', 'get', 'get-block'],
                    'default': 'summary',
                },
                'id': {'type': 'string', 'description': 'Stable ID for get or heading ID for get-section'},
                'index': {'type': 'integer', 'description': 'Required when action="get-block"'},
                'expect_sha256': {'type': 'string', 'description': 'snapshot.text_utf8_sha256 required with index or section_index'},
                'section': {
                    'type': 'array',
                    'items': {'type': 'string'},
                    'description': 'Exact heading path (e.g. ["实验结果"] or ["实验","温控"]) for get-section',
                },
                'section_index': {'type': 'integer', 'minimum': 0, 'description': 'Zero-based ordinal from sections, requires expect_sha256'},
                'check_assets': {'type': 'boolean', 'default': True},
            },
            'required': ['source'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'hrs_asset_list',
        'description': 'List files inside `project/assets/` and whether each asset is referenced in `report.md`.',
        'annotations': {'readOnlyHint': True},
        'inputSchema': {
            'type': 'object',
            'properties': {'project_dir': {'type': 'string'}},
            'required': ['project_dir'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'hrs_asset_add',
        'description': 'Validate an image/SVG/PDF/EMF file, copy it safely into `project/assets/`, and return a ready-to-insert `report-figure` block with `alt` pre-filled.',
        'annotations': {'readOnlyHint': False, 'destructiveHint': False},
        'inputSchema': {
            'type': 'object',
            'properties': {
                'project_dir': {'type': 'string'},
                'input_file': {'type': 'string'},
                'name': {'type': 'string', 'description': 'Optional ASCII filename inside assets/'},
                'figure_id': {'type': 'string', 'description': 'Optional stable fig-... ID'},
                'caption': {'type': 'string', 'default': ''},
                'alt': {'type': 'string', 'description': 'Alt text (defaults to caption)'},
            },
            'required': ['project_dir', 'input_file'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'hrs_check_fast',
        'description': 'Check source structure, headings, assets, footnotes, and currency with Python. Read fast_check_passed for this result. Use the full hrs check CLI before Word delivery.',
        'annotations': {'readOnlyHint': True},
        'inputSchema': {
            'type': 'object',
            'properties': {
                'source': {'type': 'string', 'description': 'HRS project folder or report.md'},
                'render_profile': {'type': 'string', 'enum': ['engineering', 'free']},
                'accept_numbered_headings': {'type': 'boolean', 'default': False},
            },
            'required': ['source'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'hrs_plan',
        'description': 'Read-only dry-run edit planner. Validates single or batch edits against `expect_sha256` (`snapshot.file_sha256`), writes a new plan JSON + candidate.md, and returns unified diff + `plan_sha256` without modifying `report.md`.',
        'annotations': {'readOnlyHint': False, 'destructiveHint': False},
        'inputSchema': {
            'type': 'object',
            'properties': {
                'source': {'type': 'string', 'description': 'HRS project folder or report.md'},
                'expect_sha256': {'type': 'string', 'description': 'Current snapshot.file_sha256 of report.md'},
                'output': {'type': 'string', 'description': 'New .json path in a writable temp/scratch folder (e.g. <temp>/edit_01.plan.json)'},
                'id': {'type': 'string', 'description': 'Stable object ID. For append, prepend or replace-body, use a heading ID.'},
                'section_index': {'type': 'integer', 'minimum': 0, 'description': 'Zero-based section ordinal on the expected snapshot'},
                'index': {'type': 'integer', 'description': 'Single-edit target block index'},
                'section': {
                    'type': 'array',
                    'items': {'type': 'string'},
                    'description': 'Single-edit target section heading path, e.g. ["实验结果"]',
                },
                'operation': {
                    'type': 'string',
                    'enum': ['replace', 'insert-before', 'insert-after', 'append', 'prepend', 'replace-body', 'table-patch'],
                    'default': 'replace',
                },
                'text': {'type': 'string', 'description': 'Replacement/inserted UTF-8 Markdown text (or JSON patch string for table-patch)'},
                'patch': {'type': 'object', 'description': 'Structured JSON patch object for operation="table-patch" ({set_cells, append_rows, delete_rows, caption})'},
                'operations': {
                    'type': 'array',
                    'description': 'Atomic multi-operation batch: list of {id|index|section|section_index, operation, text|patch}',
                    'items': {
                        'type': 'object',
                        'properties': {
                            'id': {'type': 'string'},
                            'index': {'type': 'integer'},
                            'section_index': {'type': 'integer', 'minimum': 0},
                            'section': {'type': 'array', 'items': {'type': 'string'}},
                            'operation': {
                                'type': 'string',
                                'enum': ['replace', 'insert-before', 'insert-after', 'append', 'prepend', 'replace-body', 'table-patch'],
                            },
                            'text': {'type': 'string'},
                            'patch': {'type': 'object'},
                        },
                        'additionalProperties': False,
                    },
                },
            },
            'required': ['source', 'expect_sha256', 'output'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'hrs_apply',
        'description': 'Commit a previously reviewed `hrs_plan` JSON to `report.md` under lock with automatic backup, verifying `expect_plan_sha256`, live `source_sha256`, and asset hashes.',
        'annotations': {'readOnlyHint': False, 'destructiveHint': False},
        'inputSchema': {
            'type': 'object',
            'properties': {
                'plan': {'type': 'string', 'description': 'Path to plan JSON produced by hrs_plan'},
                'expect_plan_sha256': {'type': 'string', 'description': 'plan_sha256 returned by hrs_plan'},
            },
            'required': ['plan', 'expect_plan_sha256'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'hrs_word_status',
        'description': 'Inspect local Word Bridge (`hrs_bridge`), WPS template scanner, Python, and Pandoc availability.',
        'annotations': {'readOnlyHint': True},
        'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
    },
]


def list_resources() -> list[dict[str, str]]:
    return [
        {
            'uri': 'hrs://skill/hrs-report',
            'name': 'hrs-report Agent Skill',
            'description': 'Bundled SKILL.md SOP for authoring and editing HRS reports',
            'mimeType': 'text/markdown',
        },
        {
            'uri': 'hrs://skill/hrs-report/syntax_and_workflows',
            'name': 'HRS Syntax & Workflows Reference',
            'description': 'Detailed batch plan JSON, diagnostic codes, and Word round-trip reference',
            'mimeType': 'text/markdown',
        },
        {
            'uri': 'hrs://schemas/all',
            'name': 'HRS Canonical Object Schemas',
            'description': 'JSON templates for report-figure, report-table, image-group, equation, and references',
            'mimeType': 'application/json',
        },
    ]


def read_resource(uri: str) -> dict[str, Any]:
    from agent_project import get_schema, skill_bundle_root
    root = skill_bundle_root()
    if uri == 'hrs://skill/hrs-report':
        text = (root / 'SKILL.md').read_text('utf-8')
        return {'contents': [{'uri': uri, 'mimeType': 'text/markdown', 'text': text}]}
    if uri == 'hrs://skill/hrs-report/syntax_and_workflows':
        text = (root / 'references/syntax_and_workflows.md').read_text('utf-8')
        return {'contents': [{'uri': uri, 'mimeType': 'text/markdown', 'text': text}]}
    if uri == 'hrs://schemas/all':
        text = json.dumps(get_schema('all'), ensure_ascii=False, indent=2)
        return {'contents': [{'uri': uri, 'mimeType': 'application/json', 'text': text}]}
    raise ValueError('Unknown resource URI: ' + str(uri))


_WORD_BRIDGE_CACHE_TTL = 10.0
_word_bridge_cache: tuple[tuple[Any, ...], float, dict[str, Any]] | None = None


def _cached_word_bridge(discover_fn, *, refresh: bool = False) -> dict[str, Any]:
    global _word_bridge_cache
    key = (
        id(discover_fn),
        os.environ.get('HRS_WORD_SUPPORT'),
        os.environ.get('HRS_WORD_PYTHON'),
        os.environ.get('HRS_BRIDGE_NODE'),
        os.environ.get('CHROMIUM_PATH'),
    )
    if not refresh and _word_bridge_cache is not None:
        cached_key, completed_at, cached_info = _word_bridge_cache
        if cached_key == key and time.monotonic() - completed_at < _WORD_BRIDGE_CACHE_TTL:
            return dict(cached_info)
    live = discover_fn()
    _word_bridge_cache = (key, time.monotonic(), dict(live))
    return live


def dispatch_tool(name: str, arguments: dict[str, Any] | None) -> tuple[dict[str, Any], bool]:
    """Execute one MCP tool call and return `(payload_dict, is_error)`."""
    args = arguments or {}
    try:
        if name == 'hrs_capabilities':
            from agent_project import discover_word_bridge
            from cli import capabilities
            return {'ok': True, **capabilities(), 'word_bridge': _cached_word_bridge(discover_word_bridge)}, False
        if name == 'hrs_schema':
            from agent_project import get_schema
            return get_schema(args.get('kind', 'all')), False
        if name == 'hrs_init':
            from agent_project import init_project
            project_dir = _check_allowed_root(Path(args['project_dir']), label='project_dir')
            return init_project(
                project_dir,
                title=args.get('title', '工程技术报告'),
                profile=args.get('profile', 'engineering'),
                theme=args.get('theme', 'blue'),
                show_equation_numbers=bool(args.get('show_equation_numbers', False)),
            ), False
        if name == 'hrs_read':
            from agent_readonly import analyze_file, project as project_ir
            src = _check_allowed_root(Path(args['source']), label='source')
            md_path = src / 'report.md' if src.is_dir() else src
            check_assets = bool(args.get('check_assets', True))
            ir = analyze_file(md_path, assets=md_path.parent / 'assets' if check_assets else None)
            action = args.get('action', 'summary')
            res = project_ir(
                ir,
                action=action,
                object_id=args.get('id'),
                block_index=args.get('index'),
                expected_sha256=args.get('expect_sha256'),
                section_path=args.get('section'),
                section_index=args.get('section_index'),
            )
            is_err = not (res.get('ok') and res.get('found', True))
            return res, is_err
        if name == 'hrs_asset_list':
            from agent_project import list_assets
            return list_assets(_check_allowed_root(Path(args['project_dir']), label='project_dir')), False
        if name == 'hrs_asset_add':
            from agent_project import add_asset
            return add_asset(
                _check_allowed_root(Path(args['project_dir']), label='project_dir'),
                _check_allowed_root(Path(args['input_file']), label='input_file'),
                name=args.get('name'),
                figure_id=args.get('figure_id'),
                caption=args.get('caption', ''),
                alt=args.get('alt'),
            ), False
        if name == 'hrs_check_fast':
            from fast_preflight import check_fast
            res = check_fast(
                _check_allowed_root(Path(args['source']), label='source'),
                render_profile=args.get('render_profile'),
                accept_numbered_headings=bool(args.get('accept_numbered_headings', False)),
            )
            return res, False
        if name == 'hrs_plan':
            from block_cli import plan, plan_batch, write_plan
            src = _check_allowed_root(Path(args['source']), label='source')
            expected = args['expect_sha256']
            output = _check_allowed_root(Path(args['output']), label='output')
            if output.suffix.lower() != '.json':
                raise ValueError('hrs_plan `output` path must end with .json')
            if args.get('operations') is not None:
                if any(args.get(k) is not None for k in ('id', 'index', 'section', 'section_index', 'text', 'patch')):
                    raise ValueError('Provide either `operations` (batch) or single-target (`id`/`index`/`section`/`section_index` + `text`/`patch`), not both')
                planned, candidate = plan_batch(src, expected, args['operations'])
            else:
                op = args.get('operation', 'replace')
                rep = args['patch'] if (op == 'table-patch' and 'patch' in args and 'text' not in args) else args.get('text')
                if rep is None:
                    raise ValueError('Single-target hrs_plan requires `text` (or `patch` for operation="table-patch")')
                planned, candidate = plan(
                    src,
                    expected,
                    rep,
                    object_id=args.get('id'),
                    index=args.get('index'),
                    section=args.get('section'),
                    section_index=args.get('section_index'),
                    operation=op,
                )
            return write_plan(output, planned, candidate), False
        if name == 'hrs_apply':
            from block_cli import apply_plan
            return apply_plan(_check_allowed_root(Path(args['plan']), label='plan'), args['expect_plan_sha256']), False
        if name == 'hrs_word_status':
            from agent_project import discover_word_bridge
            return {'ok': True, 'operation': 'word-status', **_cached_word_bridge(discover_word_bridge, refresh=True)}, False
        return {'ok': False, 'code': 'UNKNOWN_TOOL', 'error': f'Unknown MCP tool: {name}'}, True
    except Exception as exc:
        payload: dict[str, Any] = {
            'ok': False,
            'tool': name,
            'code': getattr(exc, 'code', 'TOOL_EXECUTION_FAILED'),
            'error': str(exc),
        }
        if getattr(exc, 'diagnostics', None):
            payload['diagnostics'] = exc.diagnostics
        return payload, True


def handle_rpc_message(msg: dict[str, Any]) -> dict[str, Any] | None:
    """Process a single JSON-RPC 2.0 request/notification; return response dict or None."""
    if not isinstance(msg, dict) or msg.get('jsonrpc') != '2.0':
        return {'jsonrpc': '2.0', 'id': msg.get('id') if isinstance(msg, dict) else None,
                'error': {'code': -32600, 'message': 'Invalid JSON-RPC 2.0 request'}}
    method = msg.get('method')
    req_id = msg.get('id')
    params = msg.get('params') or {}

    # Notifications have no `id` and expect no response.
    if 'id' not in msg:
        return None

    if method == 'initialize':
        from release_info import load_release
        rel = load_release()
        client_ver = params.get('protocolVersion', DEFAULT_PROTOCOL_VERSION)
        negotiated = client_ver if client_ver in SUPPORTED_PROTOCOL_VERSIONS else SUPPORTED_PROTOCOL_VERSION_FALLBACK(client_ver)
        return {
            'jsonrpc': '2.0',
            'id': req_id,
            'result': {
                'protocolVersion': negotiated,
                'capabilities': {
                    'tools': {'listChanged': False},
                    'resources': {'subscribe': False, 'listChanged': False},
                },
                'serverInfo': {
                    'name': 'html-report-studio',
                    'version': rel['python_version'],
                },
                'instructions': (
                    'HTML Report Studio (HRS) local pure-Python workspace server. '
                    'Inspect projects with hrs_read (use sections + get-section on long reports) / hrs_schema, '
                    'ingest images with hrs_asset_add, plan edits via hrs_plan (dry-run; supports table-patch), '
                    'apply reviewed plans via hrs_apply, and check source and assets via hrs_check_fast. '
                    'Export in the editor. Optional HTML and Word CLI export require extra drivers. PDF export is editor-only.'
                ),
            },
        }
    if method == 'ping':
        return {'jsonrpc': '2.0', 'id': req_id, 'result': {}}
    if method == 'tools/list':
        return {'jsonrpc': '2.0', 'id': req_id, 'result': {'tools': TOOLS}}
    if method == 'tools/call':
        tname = params.get('name')
        if not isinstance(tname, str) or not tname:
            return {'jsonrpc': '2.0', 'id': req_id,
                    'error': {'code': -32602, 'message': 'Missing tool `name` in tools/call'}}
        targs = params.get('arguments')
        if targs is not None and not isinstance(targs, dict):
            return {'jsonrpc': '2.0', 'id': req_id,
                    'error': {'code': -32602, 'message': '`arguments` must be an object'}}
        payload, is_error = dispatch_tool(tname, targs)
        return {
            'jsonrpc': '2.0',
            'id': req_id,
            'result': {
                'content': [{'type': 'text', 'text': json.dumps(payload, ensure_ascii=False)}],
                'structuredContent': payload,
                'isError': is_error,
            },
        }
    if method == 'resources/list':
        return {'jsonrpc': '2.0', 'id': req_id, 'result': {'resources': list_resources()}}
    if method == 'resources/read':
        uri = params.get('uri')
        if not isinstance(uri, str) or not uri:
            return {'jsonrpc': '2.0', 'id': req_id,
                    'error': {'code': -32602, 'message': 'Missing `uri` in resources/read'}}
        try:
            return {'jsonrpc': '2.0', 'id': req_id, 'result': read_resource(uri)}
        except Exception as exc:
            return {'jsonrpc': '2.0', 'id': req_id,
                    'error': {'code': -32602, 'message': str(exc)}}
    return {
        'jsonrpc': '2.0',
        'id': req_id,
        'error': {'code': -32601, 'message': f'Method not found: {method}'},
    }


def SUPPORTED_PROTOCOL_VERSION_FALLBACK(_client_ver: Any) -> str:
    return SUPPORTED_PROTOCOL_VERSIONS[0]


def _read_exact(instream, length: int) -> bytes:
    buf = bytearray()
    while len(buf) < length:
        chunk = instream.read(length - len(buf))
        if not chunk:
            raise ValueError(f'Unexpected EOF: expected {length} bytes, got {len(buf)}')
        buf.extend(chunk)
    return bytes(buf)


def _read_next_message(instream) -> tuple[Any, str] | tuple[None, None]:
    """Read one JSON-RPC message from binary `instream`, auto-detecting framing."""
    while True:
        line = instream.readline(MAX_FRAME_BYTES + 1)
        if not line:
            return None, None
        if len(line) > MAX_FRAME_BYTES:
            raise ValueError('Frame line exceeds maximum allowed size')
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith((b'{', b'[')):
            return json.loads(stripped.decode('utf-8')), 'newline'
        if b':' in stripped:
            headers: dict[str, bytes] = {}
            header_lines = [stripped]
            while True:
                hline = instream.readline(8192)
                if not hline:
                    raise ValueError('Unexpected EOF inside MCP frame headers')
                if hline in (b'\r\n', b'\n'):
                    break
                if len(header_lines) >= MAX_HEADER_LINES:
                    raise ValueError('Too many MCP frame headers')
                header_lines.append(hline.strip())
            for raw_hdr in header_lines:
                if b':' not in raw_hdr:
                    raise ValueError('Malformed MCP header line')
                k, v = raw_hdr.split(b':', 1)
                key = k.strip().lower().decode('ascii', errors='strict')
                if key == 'content-length' and key in headers:
                    raise ValueError('Duplicate Content-Length header')
                headers[key] = v.strip()
            if 'content-length' not in headers:
                raise ValueError('Missing Content-Length header in framed MCP message')
            try:
                length = int(headers['content-length'].decode('ascii'))
            except (UnicodeDecodeError, ValueError) as exc:
                raise ValueError('Invalid Content-Length header') from exc
            if length < 0 or length > MAX_FRAME_BYTES:
                raise ValueError(f'Content-Length out of range: {length}')
            body = _read_exact(instream, length)
            return json.loads(body.decode('utf-8')), 'content-length'
        raise ValueError('Unrecognized MCP frame')


def _write_message(outstream, payload: Any, framing: str) -> None:
    raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if framing == 'content-length':
        header = f'Content-Length: {len(raw)}\r\n\r\n'.encode('ascii')
        outstream.write(header + raw)
    else:
        outstream.write(raw + b'\n')
    outstream.flush()


def serve_stdio(instream=None, outstream=None) -> int:
    instream = sys.stdin.buffer if instream is None else instream
    outstream = sys.stdout.buffer if outstream is None else outstream
    last_framing = 'newline'
    while True:
        try:
            msg, framing = _read_next_message(instream)
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
            err = {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': f'Parse error: {exc}'}}
            _write_message(outstream, err, last_framing)
            continue
        if msg is None:
            return 0
        last_framing = framing or last_framing
        if isinstance(msg, list):
            responses = [r for item in msg if (r := handle_rpc_message(item)) is not None]
            if responses:
                _write_message(outstream, responses, framing)
        else:
            response = handle_rpc_message(msg)
            if response is not None:
                _write_message(outstream, response, framing)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog='hrs mcp',
        description='Run zero-dependency STDIO Model Context Protocol (MCP) server for HRS',
    )
    parser.add_argument('--list-tools', action='store_true', help='Print MCP tool schemas as JSON and exit')
    args = parser.parse_args(argv)
    if args.list_tools:
        if hasattr(sys.stdout, 'reconfigure'):
            sys.stdout.reconfigure(encoding='utf-8')
        print(json.dumps({'ok': True, 'tools': TOOLS, 'resources': list_resources()}, ensure_ascii=False, indent=2))
        return 0
    return serve_stdio()


if __name__ == '__main__':
    raise SystemExit(main())
