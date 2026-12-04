"""Adversarial security, concurrency, MCP framing, and Python/JS parity contracts."""
from __future__ import annotations

import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'app'
BRIDGE = ROOT / 'components' / 'hrs-wps-bridge'
for p in (str(APP), str(BRIDGE)):
    if p not in sys.path:
        sys.path.insert(0, p)

import asset_validation
import equation_contract
import export_audit
import fast_preflight
import hrs_mcp
import local_links
import object_contracts
import pipe_table_contract
import reference_context
import report_contract
import studio


def _valid_html(body: str, *, head: str = '', runtime: str | None = None) -> str:
    script = f'<script id="hrs-reader-runtime">{runtime}</script>' if runtime is not None else ''
    return (
        '<!doctype html><html><head><meta charset="utf-8">'
        + head
        + '</head><body>'
        + body
        + '<script id="report-source" type="application/json">{}</script>'
        + script
        + '</body></html>'
    )


class SecurityAuditContracts(unittest.TestCase):
    def setUp(self):
        self.canonical = (APP / 'web' / 'report_reader.js').read_text('utf-8')

    def test_export_audit_blocks_script_comment_smuggling_and_unquoted_attrs(self):
        smuggled = (
            '<!doctype html><html><head><meta charset="utf-8"></head><body>'
            '<script id=hrs-reader-runtime>window.PWNED=1</script>'
            f'<!-- <script id="hrs-reader-runtime">{self.canonical}</script> -->'
            '<script id="report-source" type="application/json">{}</script>'
            '</body></html>'
        )
        with self.assertRaises(ValueError):
            studio.audit_export(smuggled)

        dup_attr = (
            '<!doctype html><html><head><meta charset="utf-8"></head><body>'
            f'<script id="hrs-reader-runtime" id="other">{self.canonical}</script>'
            '<script id="report-source" type="application/json">{}</script>'
            '</body></html>'
        )
        with self.assertRaises(ValueError):
            studio.audit_export(dup_attr)

        fake_source = (
            '<!doctype html><html><head><meta charset="utf-8"></head><body>'
            '<!-- id="report-source" --><p>ok</p></body></html>'
        )
        with self.assertRaises(ValueError):
            studio.audit_export(fake_source)

        unclosed = (
            '<!doctype html><html><head><meta charset="utf-8"></head><body>'
            '<script id="report-source" type="application/json">{}</script>'
            '<style>body{color:red}'
        )
        with self.assertRaises(ValueError):
            studio.audit_export(unclosed)

        # Canonical current reader and prior R5 legacy reader both remain valid.
        studio.audit_export(_valid_html('<p>ok</p>', runtime=self.canonical))
        self.assertIn(
            'ee15eef0de07cd6999d2d77d36d628a0bef149d9a61d2b2653c4060c4c1d412a',
            studio.LEGACY_READER_SHA256,
        )

    def test_export_audit_blocks_charrefs_css_escapes_and_exfil_attrs(self):
        payloads = [
            _valid_html('<a href="&#106;avascript:alert(1)">x</a>'),
            _valid_html('<a href="java\tscript:alert(1)">x</a>'),
            _valid_html('<a href="vbscript:msgbox(1)">x</a>'),
            _valid_html('<div style="background:&#x75;rl(https://evil.invalid/leak)">x</div>'),
            _valid_html('<div style="background:\\75rl(https://evil.invalid/leak)">x</div>'),
            _valid_html('<p>x</p>', head='<style>body{background:\\75rl(https://evil.invalid/a.png)}</style>'),
            _valid_html('<p>x</p>', head='<style>body{background:u/*c*/rl(https://evil.invalid/a.png)}</style>'),
            _valid_html('<p>x</p>', head='<style>@\\69mport "https://evil.invalid/a.css";</style>'),
            _valid_html('<img src="data:image/png;base64,iVBORw0KGgo=" srcset="https://evil.invalid/a.png 1x">'),
            _valid_html('<a href="https://example.invalid" ping="https://evil.invalid/p">x</a>'),
            _valid_html('<video poster="https://evil.invalid/p.png"></video>'),
            _valid_html('<div background="https://evil.invalid/bg.png"></div>'),
            _valid_html('<button formaction="https://evil.invalid/f">x</button>'),
            _valid_html('<a href="file://evil.invalid/share/doc.txt">unc</a>'),
        ]
        for html in payloads:
            with self.subTest(snippet=html[:140]), self.assertRaises(ValueError):
                studio.audit_export(html)

        # Safe internal CSS fragment URL and inline base64 data URI stay allowed.
        studio.audit_export(_valid_html(
            '<svg><defs><linearGradient id="g"></linearGradient></defs>'
            '<rect style="fill:url(#g)" width="10" height="10"/></svg>'
            '<img src="data:image/png;base64,iVBORw0KGgo=">'
        ))

    def test_svg_css_escape_and_unknown_image_ext_rejected(self):
        for bad_svg in (
            b'<svg xmlns="http://www.w3.org/2000/svg"><style>rect{fill:\\75rl(https://evil.invalid/a)}</style><rect width="1" height="1"/></svg>',
            b'<svg xmlns="http://www.w3.org/2000/svg"><style>@\\69mport "https://evil.invalid/a.css";</style><rect width="1" height="1"/></svg>',
            b'<svg xmlns="http://www.w3.org/2000/svg"><rect style="fill:u/*x*/rl(https://evil.invalid/a)" width="1" height="1"/></svg>',
        ):
            with self.assertRaises(ValueError):
                asset_validation.normalize_svg(bad_svg)
        with self.assertRaises(ValueError):
            asset_validation.check_image('.unknown', b'1234')

    def test_local_links_blocks_unc_and_expanded_payload_extensions(self):
        for unc in (
            'file://attacker.invalid/share/report.txt',
            '//attacker.invalid/share/report.txt',
            '\\\\attacker.invalid\\share\\report.txt',
            '%5C%5Cattacker.invalid%5Cshare%5Creport.txt',
        ):
            with self.subTest(unc=unc), self.assertRaises(ValueError):
                local_links.path_text(unc)
        with tempfile.TemporaryDirectory(prefix='hrs-local-ext-') as tmp:
            root = Path(tmp)
            for ext in ('.iso', '.vhd', '.vhdx', '.chm', '.docm', '.xlsm', '.pptm', '.pyz', '.library-ms'):
                p = root / ('sample' + ext)
                p.write_text('x', encoding='utf-8')
                with self.subTest(ext=ext), self.assertRaises(ValueError):
                    local_links.resolve_target(str(p))

    def test_editable_import_escapes_inline_drawing_rid(self):
        import ast
        import types
        src_path = BRIDGE / 'hrs_bridge' / 'editable_import.py'
        tree = ast.parse(src_path.read_text('utf-8'))
        fn_node = next(
            n for n in tree.body
            if isinstance(n, ast.FunctionDef) and n.name == '_make_inline_drawing'
        )
        # Ensure _make_inline_drawing never builds XML via fromstring + f-string interpolation
        for child in ast.walk(fn_node):
            if isinstance(child, ast.Attribute) and child.attr == 'fromstring':
                self.fail('_make_inline_drawing must construct elements structurally, not via fromstring')
        # Execute live with lxml when available (or stdlib ElementTree fallback)
        try:
            from lxml import etree as E
        except ModuleNotFoundError:
            import xml.etree.ElementTree as E
        ns = {
            'E': E,
            'W': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main',
            'WP': 'http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing',
            'A': 'http://schemas.openxmlformats.org/drawingml/2006/main',
            'PIC': 'http://schemas.openxmlformats.org/drawingml/2006/picture',
            'R': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
        }
        if E.__name__ == 'xml.etree.ElementTree':
            class _Adapter:
                @staticmethod
                def Element(tag, attrib=None, nsmap=None):
                    return E.Element(tag, attrib or {})
                SubElement = staticmethod(E.SubElement)
            ns['E'] = _Adapter
        code = compile(ast.Module(body=[fn_node], type_ignores=[]), str(src_path), 'exec')
        exec(code, ns)
        malicious_rid = 'rId1" injected="yes"><evil/>'
        node = ns['_make_inline_drawing'](malicious_rid)
        blips = node.findall(f'.//{{{ns["A"]}}}blip')
        self.assertEqual(len(blips), 1)
        self.assertEqual(blips[0].get(f'{{{ns["R"]}}}embed'), malicious_rid)
        self.assertEqual(len(node.findall('.//evil')), 0)

    def test_mcp_framing_resilience_and_output_guards(self):
        # Reversed LSP headers + malformed length + valid follow-up request
        req1 = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'ping'}).encode('utf-8')
        req2 = json.dumps({'jsonrpc': '2.0', 'id': 2, 'method': 'ping'}).encode('utf-8')
        stream = (
            b'Content-Type: application/vscode-jsonrpc; charset=utf-8\r\n'
            + f'Content-Length: {len(req1)}\r\n\r\n'.encode('ascii')
            + req1
            + b'Content-Length: not-an-int\r\n\r\n'
            + b'Content-Length: 999999999\r\n\r\n'
            + f'Content-Length: {len(req2)}\r\n\r\n'.encode('ascii')
            + req2
        )
        out = io.BytesIO()
        self.assertEqual(hrs_mcp.serve_stdio(io.BytesIO(stream), out), 0)
        raw_out = out.getvalue().decode('utf-8')
        self.assertIn('"id":1', raw_out)
        self.assertIn('-32700', raw_out)
        self.assertIn('"id":2', raw_out)

        # hrs_plan must require .json output and respect HRS_MCP_ALLOWED_ROOTS
        with tempfile.TemporaryDirectory(prefix='hrs-mcp-guard-') as tmp:
            root = Path(tmp)
            proj = root / 'proj'
            proj.mkdir()
            (proj / 'assets').mkdir()
            md = proj / 'report.md'
            md.write_text('# Demo\n\nBody.\n', encoding='utf-8')
            sha = hashlib.sha256(md.read_bytes()).hexdigest()
            payload, is_err = hrs_mcp.dispatch_tool('hrs_plan', {
                'source': str(proj),
                'expect_sha256': sha,
                'output': str(root / 'evil.bat'),
                'index': 1,
                'text': 'Updated.\n',
            })
            self.assertTrue(is_err)
            self.assertIn('.json', payload['error'])

            outside = root / 'outside.plan.json'
            with patch.dict(os.environ, {'HRS_MCP_ALLOWED_ROOTS': str(proj)}):
                payload2, is_err2 = hrs_mcp.dispatch_tool('hrs_plan', {
                    'source': str(proj),
                    'expect_sha256': sha,
                    'output': str(outside),
                    'index': 1,
                    'text': 'Updated.\n',
                })
                self.assertTrue(is_err2)
                self.assertIn('HRS_MCP_ALLOWED_ROOTS', payload2['error'])

    def test_report_contract_checks_source_asset_links(self):
        with tempfile.TemporaryDirectory(prefix='hrs-src-link-') as tmp:
            assets = Path(tmp) / 'assets'
            assets.mkdir()
            (assets / '0123456789abcdef.png').write_bytes(b'\x89PNG\r\n\x1a\n' + b'\x00' * 16)
            (assets / '0123456789abcdef.pdf').write_bytes(b'%PDF-1.4\n%%EOF\n')
            md = (
                '```report-figure\n'
                + json.dumps({
                    'schema': 'report-figure-v1',
                    'id': 'fig-pdf1',
                    'caption': 'PDF plot',
                    'kind': 'image',
                    'src': 'assets/0123456789abcdef.png',
                    'sourceAsset': 'assets/0123456789abcdef.pdf',
                })
                + '\n```\n'
            )
            orig_asset_file = report_contract.asset_file

            def reject_pdf(root, name):
                if str(name).endswith('.pdf'):
                    raise ValueError('simulated symlink')
                return orig_asset_file(root, name)

            with patch.object(report_contract, 'asset_file', side_effect=reject_pdf):
                ir = report_contract.analyze(md, assets=assets)
            codes = [d['code'] for d in ir['diagnostics']]
            self.assertIn('INVALID_ASSET', codes)


class StudioConcurrencyAndOriginContracts(unittest.TestCase):
    def test_recent_thread_safety_pdf_lock_release_and_cross_port_origin(self):
        with tempfile.TemporaryDirectory(prefix='hrs-conc-') as tmp:
            base = Path(tmp)
            project = base / 'project'
            (project / 'assets').mkdir(parents=True)
            (project / 'output').mkdir(parents=True)
            md_bytes = b'# Concurrency\n\nBody.\n'
            (project / 'report.md').write_bytes(md_bytes)
            rev = hashlib.sha256(md_bytes).hexdigest()
            (project / 'output' / '报告_单文件.html').write_text(_valid_html('<p>ok</p>'), encoding='utf-8')

            class Quiet(studio.Handler):
                def log_message(self, *args):
                    pass

            server = studio.StudioServer(('127.0.0.1', 0), project, base / 'workspace')
            server.RequestHandlerClass = Quiet
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            port = server.server_port

            def raw_request(method: str, path: str, body: dict | None = None, headers: dict | None = None):
                conn = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
                try:
                    hdrs = dict(headers or {})
                    data = None
                    if body is not None:
                        data = json.dumps(body).encode('utf-8')
                        hdrs.setdefault('Content-Type', 'application/json')
                    conn.request(method, path, body=data, headers=hdrs)
                    resp = conn.getresponse()
                    raw = resp.read()
                    return resp.status, json.loads(raw.decode('utf-8'))
                finally:
                    conn.close()

            try:
                # 1. Cross-port Origin and Sec-Fetch-Site: same-site must be rejected on POST
                st_wrong_port, _ = raw_request(
                    'POST', '/api/validate',
                    {'markdown': '# A\n', 'render_profile': 'engineering'},
                    {'Origin': f'http://127.0.0.1:{port + 1}'},
                )
                self.assertEqual(st_wrong_port, 403)
                st_same_site, _ = raw_request(
                    'POST', '/api/validate',
                    {'markdown': '# A\n', 'render_profile': 'engineering'},
                    {'Sec-Fetch-Site': 'same-site'},
                )
                self.assertEqual(st_same_site, 403)
                st_same_origin, res_ok = raw_request(
                    'POST', '/api/validate',
                    {'markdown': '# A\n', 'render_profile': 'engineering'},
                    {'Origin': f'http://127.0.0.1:{port}', 'Sec-Fetch-Site': 'same-origin'},
                )
                self.assertEqual(st_same_origin, 200, res_ok)

                # 2. Concurrent recent() reads while mappings mutate under server.lock
                stop = threading.Event()
                errors: list[Exception] = []

                def mutator():
                    for i in range(60):
                        key = f'{i:032x}'
                        with server.lock:
                            server.registry.mapping[key] = str(project)
                            server.registry.mapping.pop(key, None)

                def reader():
                    while not stop.is_set():
                        try:
                            server.recent()
                        except Exception as exc:
                            errors.append(exc)
                            break

                t_r = threading.Thread(target=reader)
                t_m = threading.Thread(target=mutator)
                t_r.start()
                t_m.start()
                t_m.join(timeout=5)
                stop.set()
                t_r.join(timeout=5)
                self.assertEqual(errors, [])

                # 3. POST /api/pdf must NOT hold server.lock while render_pdf runs
                entered = threading.Event()
                release = threading.Event()
                pdf_result: list[tuple[int, dict]] = []

                def slow_pdf(_html_path: Path, pdf_path: Path):
                    entered.set()
                    release.wait(timeout=5)
                    pdf_path.write_bytes(b'%PDF-1.4\n' + b'0' * 128 + b'\n%%EOF\n')

                def run_pdf():
                    pdf_result.append(raw_request('POST', '/api/pdf', {'document_id': 'legacy', 'revision': rev}))

                with patch.object(studio, 'render_pdf', side_effect=slow_pdf):
                    t_pdf = threading.Thread(target=run_pdf)
                    t_pdf.start()
                    self.assertTrue(entered.wait(timeout=3), 'render_pdf did not start')
                    # While render_pdf is blocked, POST /api/draft acquires server.lock and must succeed immediately.
                    st_draft, draft_res = raw_request('POST', '/api/draft', {
                        'document_id': 'legacy',
                        'draft_id': 'd' * 32,
                        'template': 'engineering',
                        'base_revision': rev,
                        'seq': 1,
                        'markdown': '# Concurrency\n\nBody updated while PDF renders.\n',
                    })
                    self.assertEqual(st_draft, 200, draft_res)
                    release.set()
                    t_pdf.join(timeout=5)
                self.assertEqual(len(pdf_result), 1)
                self.assertEqual(pdf_result[0][0], 200, pdf_result[0])
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=3)


class CrossLanguageParityContracts(unittest.TestCase):
    def _run_node(self, script: str) -> dict:
        node = shutil.which('node')
        if not node:
            self.skipTest('node not available')
        proc = subprocess.run(
            [node, '-e', script],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding='utf-8',
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        return json.loads(proc.stdout)

    def test_object_schema_pipe_table_equation_and_reader_parity(self):
        # 1. report-figure without alt passes in both Python and JS; EMF+jpg fails in both; bool rejected in Python
        fig_no_alt = {
            'schema': 'report-figure-v1',
            'id': 'fig-noalt',
            'caption': 'No alt figure',
            'kind': 'image',
            'src': 'assets/0123456789abcdef.png',
        }
        self.assertEqual(object_contracts.validate_figure(fig_no_alt)['alt'], '')
        fig_emf_jpg = {
            **fig_no_alt,
            'id': 'fig-emfjpg',
            'src': 'assets/0123456789abcdef.jpg',
            'sourceAsset': 'assets/0123456789abcdef.emf',
        }
        with self.assertRaises(object_contracts.ContractError):
            object_contracts.validate_figure(fig_emf_jpg)
        for bad_rend in (
            {'format': 'png', 'page': True},
            {'format': 'png', 'page': 1, 'width': True},
            {'format': 'png', 'page': 1, 'height': False},
        ):
            with self.assertRaises(object_contracts.ContractError):
                object_contracts.validate_figure({**fig_no_alt, 'rendition': bad_rend})

        # 2. Indented pipe table & pipe table immediately followed by heading
        tricky_tables = (
            '# Title\n\n'
            '    | Indented | Code |\n'
            '    | --- | --- |\n'
            '    | 1 | 2 |\n\n'
            '| A | B |\n'
            '| --- | --- |\n'
            '| 1 | 2 |\n'
            '## Result A | B\n'
        )
        ir_tbl = report_contract.analyze(tricky_tables)
        py_tables = [b for b in ir_tbl['blocks'] if b['type'] == 'table']
        py_headings = [b['text'] for b in ir_tbl['blocks'] if b['type'] == 'heading']
        self.assertEqual(len(py_tables), 1)
        self.assertEqual(len(py_tables[0]['data']['rows']), 2)  # header + 1 data row, NOT heading
        self.assertEqual(py_headings, ['Title', 'Result A | B'])

        # 3. Trailing \\ before $$ or \]
        eq_dollar = equation_contract.parse_equation('$$a \\\\$$\n')
        eq_bracket = equation_contract.parse_equation('\\[a \\\\\\]\n')
        eq_escaped_dollar = equation_contract.parse_equation('$$a \\$$\n')
        eq_escaped_bracket = equation_contract.parse_equation('\\[a \\\\]\n')
        self.assertIsNotNone(eq_dollar)
        self.assertEqual(eq_dollar['latex'], 'a \\\\')
        self.assertIsNotNone(eq_bracket)
        self.assertEqual(eq_bracket['latex'], 'a \\\\')
        self.assertIsNone(eq_escaped_dollar)
        self.assertIsNone(eq_escaped_bracket)

        # 4. Footnote definition line-1 reference + fast_preflight parity
        with tempfile.TemporaryDirectory(prefix='hrs-fast-parity-') as tmp:
            proj = Path(tmp) / 'proj'
            (proj / 'assets').mkdir(parents=True)
            (proj / 'assets' / '0123456789abcdef.png').write_bytes(b'\x89PNG\r\n\x1a\n' + b'\x00' * 16)
            md = (
                '# Main\n\n'
                '> 摘要：第一段摘要。\n\n'
                '> 摘要：第二段摘要。\n\n'
                '## 章节\n\n'
                '正文引用[^n1]，含 <div>raw</div>。\n\n'
                '> ```bash\n'
                '> echo $100\n'
                '> [^fake_in_fence]: not a def\n'
                '> ```\n\n'
                '<!--\n[^fake_in_comment]: not a def\n-->\n\n'
                '```report-figure\n'
                + json.dumps(fig_no_alt)
                + '\n```\n\n'
                '[^n1]: 参见 @fig:fig-noalt 说明。\n'
            )
            (proj / 'report.md').write_text(md, encoding='utf-8')
            ir_fn = report_contract.analyze(md, assets=proj / 'assets')
            self.assertEqual([r['target'] for r in ir_fn['references']], ['fig-noalt'])
            fast = fast_preflight.check_fast(proj, render_profile='engineering')
            codes = {d['code'] for d in fast['diagnostics']}
            self.assertIn('ENGINEERING_HTML_LITERAL', codes)
            self.assertIn('MULTIPLE_ABSTRACTS', codes)
            self.assertNotIn('UNESCAPED_CURRENCY', codes)
            self.assertNotIn('UNDEFINED_FOOTNOTE', codes)
            self.assertNotIn('DUPLICATE_FOOTNOTE', codes)
            self.assertTrue(fast['fast_check_passed'], fast['diagnostics'])

        # 5. Cross-check identical JS modules in Node
        js_out = self._run_node(
            f"""
            const path = require('node:path');
            const web = path.resolve('app/web');
            const Catalog = require(path.join(web, 'object_catalog.js'));
            const Pipe = require(path.join(web, 'pipe_tables.js'));
            const Eq = require(path.join(web, 'report_equations.js'));
            const Source = require(path.join(web, 'source_blocks.js'));
            const markedMod = require(path.join(web, 'vendor/marked.js'));
            const marked = markedMod.marked || markedMod;
            Pipe.installMarked(marked);
            Eq.installMarked(marked);

            const figNoAlt = {json.dumps(fig_no_alt)};
            const figEmfJpg = {json.dumps(fig_emf_jpg)};
            const noAltOk = Catalog.validObject('report-figure', figNoAlt);
            const emfJpgOk = Catalog.validObject('report-figure', figEmfJpg);

            const tricky = {json.dumps(tricky_tables)};
            const tokens = marked.lexer(tricky);
            const jsTables = tokens.filter(t => t.type === 'table');
            const jsHeadings = tokens.filter(t => t.type === 'heading').map(t => t.text);

            const eqDollar = Eq.parse('$$a \\\\\\\\$$\\n');
            const eqBracket = Eq.parse('\\\\[a \\\\\\\\\\\\]\\n');
            const eqEscDollar = Eq.parse('$$a \\\\$$\\n');
            const eqEscBracket = Eq.parse('\\\\[a \\\\\\\\]\\n');

            // Verify reader core accepts >100 entries in v2 assetIndex (e.g. 150 PDFs + 150 PNGs = 300)
            const ReaderCore = require(path.join(web, 'report_reader_core.js'));
            const assetIndex = {{}}, blobs = {{}};
            const fakeHash = 'a'.repeat(64);
            for (let i = 0; i < 150; i++) {{
              const hex = i.toString(16).padStart(16, '0');
              assetIndex['assets/' + hex + '.png'] = {{ blobId: 'sha256:' + fakeHash }};
              assetIndex['assets/' + hex + '.pdf'] = {{ blobId: 'sha256:' + fakeHash }};
            }}
            blobs['sha256:' + fakeHash] = {{ mime: 'application/pdf', bytes: 64, base64: 'JVBERi0xLjQK' }};
            const fakeDoc = {{
              getElementById(id) {{
                if (id === 'report-source') return {{ textContent: JSON.stringify({{ format: 'html-report-studio-v2', profile: {{ sourceMode: 'recompilable' }}, assetIndex, blobs }}) }};
                return null;
              }}
            }};
            const meta = ReaderCore.pdfAssetStore(fakeDoc, {{}}).readMeta('0000000000000095.pdf');

            console.log(JSON.stringify({{
              noAltOk,
              emfJpgOk,
              jsTableCount: jsTables.length,
              jsTableRows: jsTables[0] ? jsTables[0].rows.length + 1 : 0,
              jsHeadings,
              eqDollar: eqDollar ? eqDollar.tex : null,
              eqBracket: eqBracket ? eqBracket.tex : null,
              eqEscDollar: Boolean(eqEscDollar),
              eqEscBracket: Boolean(eqEscBracket),
              readerPdfBytes: meta.length,
            }}));
            """
        )
        self.assertTrue(js_out['noAltOk'])
        self.assertFalse(js_out['emfJpgOk'])
        self.assertEqual(js_out['jsTableCount'], 1)
        self.assertEqual(js_out['jsTableRows'], 2)
        self.assertEqual(js_out['jsHeadings'], py_headings)
        self.assertEqual(js_out['eqDollar'], 'a \\\\')
        self.assertEqual(js_out['eqBracket'], 'a \\\\')
        self.assertFalse(js_out['eqEscDollar'])
        self.assertFalse(js_out['eqEscBracket'])
        self.assertEqual(js_out['readerPdfBytes'], 64)


class P2ArchitectureAndTablePatchContracts(unittest.TestCase):
    def test_table_patch_enhanced_merged_and_pipe_tables_with_batch_mcp_and_bom(self):
        import agent_readonly
        import block_cli

        merged_table = {
            'schema': 'report-table-v1',
            'id': 'tbl-merged',
            'caption': '原合并表',
            'columnWidths': [30, 35, 35],
            'align': ['left', 'right', 'center'],
            'verticalAlign': 'middle',
            'rows': [
                [{'text': '分组', 'rowspan': 1, 'colspan': 1}, {'text': '指标', 'rowspan': 1, 'colspan': 2}, None],
                [{'text': 'A组', 'rowspan': 2, 'colspan': 1}, {'text': '$10.0$', 'rowspan': 1, 'colspan': 1}, {'text': '旧1', 'rowspan': 1, 'colspan': 1}],
                [None, {'text': '$20.0$', 'rowspan': 1, 'colspan': 1}, {'text': '旧2', 'rowspan': 1, 'colspan': 1}],
                [{'text': 'B组', 'rowspan': 1, 'colspan': 1}, {'text': '$30.0$', 'rowspan': 1, 'colspan': 1}, {'text': '待删', 'rowspan': 1, 'colspan': 1}],
            ],
        }
        md = (
            '\ufeff# 表格局部编辑测试\r\n\r\n'
            '## 结果\r\n\r\n'
            '旧结论。\r\n\r\n'
            '```report-table\r\n'
            + json.dumps(merged_table, ensure_ascii=False, indent=2).replace('\n', '\r\n')
            + '\r\n```\r\n\r\n'
            '| 参数 | 数值 |\r\n'
            '| :--- | ---: |\r\n'
            '| 波长 | 248 nm |\r\n'
            '| 脉宽 | 20 ns |\r\n'
            ': 光学参数 {#tbl-pipe}\r\n'
        )
        with tempfile.TemporaryDirectory(prefix='hrs-p2-table-') as tmp:
            root = Path(tmp)
            proj = root / 'proj'
            (proj / 'assets').mkdir(parents=True)
            report = proj / 'report.md'
            report.write_bytes(md.encode('utf-8'))

            # 1. BOM metadata surfaced cleanly in read & check_fast
            ir_file = agent_readonly.analyze_file(proj)
            self.assertTrue(ir_file['source_snapshot']['has_bom'])
            self.assertEqual(ir_file['source_snapshot']['encoding'], 'utf-8-sig')
            fast = fast_preflight.check_fast(proj, render_profile='engineering')
            self.assertTrue(fast['source_snapshot']['has_bom'])
            self.assertEqual(fast['source_snapshot']['encoding'], 'utf-8-sig')
            sha = ir_file['source_snapshot']['file_sha256']

            # 2. Refuses editing covered null placeholder or deleting spanned/header row
            with self.assertRaisesRegex(ValueError, '合并占位'):
                block_cli.plan(proj, sha, {'set_cells': [{'row': 2, 'col': 0, 'text': 'bad'}]}, object_id='tbl-merged', operation='table-patch')
            with self.assertRaisesRegex(ValueError, '表头'):
                block_cli.plan(proj, sha, {'delete_rows': [0]}, object_id='tbl-merged', operation='table-patch')
            with self.assertRaisesRegex(ValueError, '纵向合并'):
                block_cli.plan(proj, sha, {'delete_rows': [2]}, object_id='tbl-merged', operation='table-patch')

            # 3. Atomic batch via MCP hrs_plan: section replace-body + enhanced table-patch + pipe table-patch
            plan_path = root / 'p2.plan.json'
            payload, is_err = hrs_mcp.dispatch_tool('hrs_plan', {
                'source': str(proj),
                'expect_sha256': sha,
                'output': str(plan_path),
                'operations': [
                    {
                        'id': 'tbl-merged',
                        'operation': 'table-patch',
                        'patch': {
                            'caption': '更新后合并表',
                            'set_cells': [{'row': 1, 'col': 0, 'text': 'A组(主)'}, {'row': 2, 'col': 1, 'text': '$24.5$'}],
                            'delete_rows': [3],
                            'append_rows': [['C组', '$40.0$', '新增']],
                        },
                    },
                    {
                        'id': 'tbl-pipe',
                        'operation': 'table-patch',
                        'patch': {
                            'caption': '修订光学参数',
                            'set_cells': [{'row': 1, 'col': 1, 'text': '248.33 | nm'}],
                            'delete_rows': [2],
                            'append_rows': [['重频', '4 kHz']],
                        },
                    },
                ],
            })
            self.assertFalse(is_err, payload)
            applied, apply_err = hrs_mcp.dispatch_tool('hrs_apply', {
                'plan': str(plan_path),
                'expect_plan_sha256': payload['plan_sha256'],
            })
            self.assertFalse(apply_err, applied)

            raw_after = report.read_bytes()
            self.assertTrue(raw_after.startswith(b'\xef\xbb\xbf'), 'UTF-8 BOM must stay intact')
            text_after = raw_after.decode('utf-8')
            self.assertIn('\r\n', text_after)
            ir_after = agent_readonly.analyze_file(proj)
            tbl_m = agent_readonly.project(ir_after, 'get', object_id='tbl-merged')['block']['data']
            self.assertEqual(tbl_m['caption'], '更新后合并表')
            self.assertEqual(tbl_m['columnWidths'], [30, 35, 35])
            self.assertEqual(tbl_m['verticalAlign'], 'middle')
            self.assertEqual(tbl_m['rows'][1][0]['text'], 'A组(主)')
            self.assertEqual(tbl_m['rows'][1][0]['rowspan'], 2)
            self.assertIsNone(tbl_m['rows'][2][0])
            self.assertEqual(tbl_m['rows'][2][1]['text'], '$24.5$')
            self.assertEqual(len(tbl_m['rows']), 4)
            self.assertEqual([c['text'] for c in tbl_m['rows'][3]], ['C组', '$40.0$', '新增'])

            tbl_p = agent_readonly.project(ir_after, 'get', object_id='tbl-pipe')['block']['data']
            self.assertEqual(tbl_p['caption'], '修订光学参数')
            self.assertEqual(tbl_p['rows'][1], ['波长', '248.33 | nm'])
            self.assertEqual(tbl_p['rows'][2], ['重频', '4 kHz'])
            self.assertEqual(tbl_p['align'], ['left', 'right'])

    def test_backend_domain_service_runs_without_http_handler(self):
        import re
        import studio_domain
        import studio_exports

        # Static decoupling check: zero `handler._*` or `handler: Any` in companion modules
        for fname in ('studio_exports.py', 'studio_projects.py', 'studio_uploads.py'):
            src = (APP / fname).read_text('utf-8')
            self.assertNotRegex(src, r'\bhandler\._', f'{fname} still reaches into private handler methods')
            self.assertNotRegex(src, r'\bhandler:\s*Any\b', f'{fname} still accepts untyped handler: Any')

        # Direct HTTP-free execution of StudioWorkspaceDomain + readonly_export_snapshot + housekeeping_scan
        with tempfile.TemporaryDirectory(prefix='hrs-p2-domain-') as tmp:
            base = Path(tmp)
            proj = base / 'project'
            (proj / 'assets').mkdir(parents=True)
            (proj / 'output').mkdir(parents=True)
            (proj / 'assets' / '0123456789abcdef.png').write_bytes(b'\x89PNG\r\n\x1a\n' + b'\x00' * 16)
            (proj / 'assets' / 'fedcba9876543210.png').write_bytes(b'\x89PNG\r\n\x1a\n' + b'\x00' * 16)
            md = '# 领域层单测\n\n![主图](assets/0123456789abcdef.png)\n'
            (proj / 'report.md').write_bytes(md.encode('utf-8'))
            rev = hashlib.sha256(md.encode('utf-8')).hexdigest()

            server = studio.StudioServer(('127.0.0.1', 0), proj, base / 'workspace')
            try:
                domain = server.domain
                self.assertIsInstance(domain, studio_domain.StudioWorkspaceDomain)
                snap = studio_exports.readonly_export_snapshot(domain, {
                    'document_id': 'legacy',
                    'draft_id': 'a' * 32,
                    'revision': rev,
                    'markdown': md,
                    'render_profile': 'engineering',
                    'source_mode': 'recompilable',
                })
                self.assertIn('0123456789abcdef.png', snap['files'])
                scan = domain.housekeeping_scan({'document_id': 'legacy', 'revision': rev})
                self.assertTrue(scan['ok'])
                unused_names = [f['name'] for g in scan['groups'] if g['status'] == 'unused' for f in g['files']]
                self.assertIn('fedcba9876543210.png', unused_names)
                with self.assertRaises(studio_domain.StudioActionError) as ctx:
                    domain.verify_revision({'revision': '0' * 64}, md.encode('utf-8'))
                self.assertEqual(ctx.exception.status, 409)
            finally:
                server.server_close()

    def test_frontend_module_contracts_are_narrow_and_complete(self):
        import re
        web = APP / 'web'
        appjs = (web / 'app.js').read_text('utf-8')
        self.assertNotIn('const sharedCtx=', appjs)
        self.assertIn('const MODULE_CONTRACTS=Object.freeze(', appjs)

        # Parse MODULE_CONTRACTS and moduleHub keys via Node and cross-check every module file
        node = shutil.which('node')
        if not node:
            self.skipTest('node not available')
        script = r"""
        const fs = require('node:fs');
        const path = require('node:path');
        const web = path.resolve('app/web');
        const appSrc = fs.readFileSync(path.join(web, 'app.js'), 'utf8');
        const mContracts = appSrc.match(/const MODULE_CONTRACTS=Object\.freeze\((\{[\s\S]*?\})\);/);
        const contracts = Function('return (' + mContracts[1] + ')')();
        const mHub = appSrc.match(/const moduleHub=\{([\s\S]*?)\n\};/);
        // Extract only top-level property names of moduleHub (depth 0 inside `{...}`)
        const hubKeys = new Set();
        const body = mHub[1];
        let depth = 0, i = 0;
        while (i < body.length) {
          const ch = body[i];
          if (ch === '{' || ch === '(' || ch === '[') { depth++; i++; continue; }
          if (ch === '}' || ch === ')' || ch === ']') { depth--; i++; continue; }
          if (depth === 0 && /[A-Za-z_$]/.test(ch)) {
            let j = i;
            while (j < body.length && /[A-Za-z0-9_$]/.test(body[j])) j++;
            const name = body.slice(i, j);
            let k = j;
            while (k < body.length && /\s/.test(body[k])) k++;
            if (body[k] === ':' || body[k] === ',' || k === body.length) {
              hubKeys.add(name);
              if (body[k] === ':') {
                // Skip value expression until top-level comma
                i = k + 1;
                while (i < body.length) {
                  const c2 = body[i];
                  if (c2 === '{' || c2 === '(' || c2 === '[') depth++;
                  else if (c2 === '}' || c2 === ')' || c2 === ']') depth--;
                  else if (c2 === ',' && depth === 0) { i++; break; }
                  i++;
                }
                continue;
              }
            }
            i = j;
            continue;
          }
          i++;
        }
        const files = {
          editorChrome: 'editor_chrome.js',
          mathTypeset: 'math_typeset.js',
          tableCards: 'table_cards.js',
          figureDialogs: 'figure_dialogs.js',
          previewEditor: 'preview_editor.js',
          previewNav: 'preview_navigation.js',
          checkUI: 'document_check_ui.js',
          htmlExporter: 'html_exporter.js',
          projectLifecycle: 'project_lifecycle.js',
          referenceCommands: 'reference_commands.js',
        };
        const missing = [], extra = [], allDeclared = new Set();
        for (const [name, fname] of Object.entries(files)) {
          const src = fs.readFileSync(path.join(web, fname), 'utf8');
          const used = new Set();
          for (const d of src.matchAll(/const\s*\{([^}]+)\}\s*=\s*ctx\b/g)) {
            for (const part of d[1].split(',')) {
              const k = part.trim().split(':')[0].split('=')[0].strip?.() || part.trim().split(':')[0].split('=')[0].trim();
              if (k) used.add(k);
            }
          }
          for (const m of src.matchAll(/\bctx\.([A-Za-z0-9_$]+)/g)) used.add(m[1]);
          const declared = new Set(contracts[name]);
          for (const k of declared) { allDeclared.add(k); if (!hubKeys.has(k)) missing.push('hub:' + name + '.' + k); }
          for (const k of used) if (!declared.has(k)) missing.push(name + '.' + k);
          for (const k of declared) if (!used.has(k)) extra.push(name + '.' + k);
        }
        const deadHub = [...hubKeys].filter(k => !allDeclared.has(k));
        console.log(JSON.stringify({
          missing, extra, deadHub,
          hubCount: hubKeys.size,
          mathCount: contracts.mathTypeset.length,
          checkCount: contracts.checkUI.length,
        }));
        """
        proc = subprocess.run([node, '-e', script], cwd=str(ROOT), capture_output=True, text=True, encoding='utf-8', check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        res = json.loads(proc.stdout)
        self.assertEqual(res['missing'], [], res)
        self.assertEqual(res['extra'], [], res)
        self.assertEqual(res['deadHub'], [], res)
        self.assertLess(res['mathCount'], 20)
        self.assertLess(res['checkCount'], 20)

    def test_leading_whitespace_links_unified_across_js_python_and_audit(self):
        # Python local_links must classify leading-space file:// and UNC hrefs as text-only
        for bad in (
            ' file://server/share/a.txt',
            ' \\\\server\\share\\a.txt',
            ' //server/share/a.txt',
            '   ',
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                local_links.path_text(bad)
        self.assertEqual(
            local_links.text_only_file_links([
                ' file://server/share/a.txt',
                ' \\\\server\\share\\a.txt',
                'file:///C:/valid/local.txt',
            ]),
            [' file://server/share/a.txt', ' \\\\server\\share\\a.txt'],
        )
        # export_audit blocks un-downgraded UNC and protocol-relative links too
        for bad_html in (
            _valid_html('<a href=" file://server/share/a.txt">doc</a>'),
            _valid_html('<a href="\\\\server\\share\\a.txt">doc</a>'),
            _valid_html('<a href=" \\\\server\\share\\a.txt">doc</a>'),
            _valid_html('<a href="//evil.invalid/share/a.txt">doc</a>'),
        ):
            with self.subTest(html=bad_html[:100]), self.assertRaises(ValueError):
                studio.audit_export(bad_html)

        # JS external_links.js must trim before scheme/UNC checks (closing ` javascript:` bypass)
        node = shutil.which('node')
        if not node:
            self.skipTest('node not available')
        js_check = r"""
        const links = require('./app/web/external_links.js');
        const cases = [
          [' javascript:alert(1)', null, false],
          [' vbscript:msgbox(1)', null, false],
          [' data:text/html,hi', null, false],
          [' file://server/share/a.txt', 'file://server/share/a.txt', true],
          [' \\\\server\\share\\a.txt', '\\\\server\\share\\a.txt', true],
          [' //server/share/a.txt', null, true],
          [' file:///C:/a.txt', 'file:///C:/a.txt', true],
          ['   ', null, false],
          ['./notes.txt', './notes.txt', false],
        ];
        for (const [inp, expSafe, expFile] of cases) {
          const gotSafe = links.safeLink(inp);
          const gotFile = links.isExportFileLink(inp);
          if (gotSafe !== expSafe || gotFile !== expFile) {
            throw new Error(JSON.stringify({inp, gotSafe, expSafe, gotFile, expFile}));
          }
        }
        """
        proc = subprocess.run([node, '-e', js_check], cwd=str(ROOT), capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)

    def test_blockquote_link_definitions_match_marked(self):
        cases = [
            ('> [unused]: ignored.png\n[k]: assets/real.png\n\n![fig][k]\n\n[k]: example.png\n', ['assets/real.png']),
            ('![pic][k]\n\n> [k]: assets/a.png\n', ['assets/a.png']),
            ('![pic][k]\n\n> hello\n> [k]: assets/a.png\n', []),
            ('![pic][k]\n\n> hello\n>\n> [k]: assets/a.png\n', ['assets/a.png']),
            ('![pic][k]\n\n> > [k]: assets/a.png\n', ['assets/a.png']),
            # P1: code fences, indented code, and HTML comments inside blockquotes
            # must never preempt real body link definitions (even with blank `>` lines).
            (
                '> ```md\n>\n> [k]: assets/example.png\n> ```\n\n![fig][k]\n\n[k]: assets/real.png\n',
                ['assets/real.png'],
            ),
            (
                '> ~~~md\n>\n> [k]: assets/example.png\n> ~~~\n\n![fig][k]\n\n[k]: assets/real.png\n',
                ['assets/real.png'],
            ),
            (
                '> > ```md\n> >\n> > [k]: assets/example.png\n> > ```\n\n![fig][k]\n\n[k]: assets/real.png\n',
                ['assets/real.png'],
            ),
            (
                '>     [k]: assets/example.png\n\n![fig][k]\n\n[k]: assets/real.png\n',
                ['assets/real.png'],
            ),
            (
                '> <!--\n>\n> [k]: assets/example.png\n> -->\n\n![fig][k]\n\n[k]: assets/real.png\n',
                ['assets/real.png'],
            ),
        ]
        for md, expected in cases:
            with self.subTest(md=md):
                self.assertEqual(report_contract.analyze(md)['assets'], expected)

        # P1 end-to-end import check: only the real body image is imported.
        import markdown_import
        png = (
            b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
            b'\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc```\x00\x00'
            b'\x00\x04\x00\x01\xf6\x178U\x00\x00\x00\x00IEND\xaeB`\x82'
        )
        with tempfile.TemporaryDirectory(prefix='hrs-bq-import-') as tmp:
            folder = Path(tmp)
            (folder / 'real.png').write_bytes(png)
            src = folder / 'draft.md'
            src.write_text(
                '> ```md\n>\n> [k]: example.png\n> ```\n\n![fig][k]\n\n[k]: real.png\n',
                encoding='utf-8',
            )
            imported = markdown_import.prepare_markdown_import(src, asset_validation.check_image)
            self.assertEqual(list(imported['asset_map']), ['real.png'])

        # P2: heading recognition must be invariant to whether the document contains images.
        base_doc = '> [k]: assets/a.png\nTitle {#sec-sample}\n---\n'
        with_img = base_doc + '\n![other](assets/other.png)\n'
        ir_base = report_contract.analyze(base_doc)
        ir_img = report_contract.analyze(with_img)
        self.assertEqual([b for b in ir_base['blocks'] if b['type'] == 'heading'], [])
        self.assertEqual([b for b in ir_img['blocks'] if b['type'] == 'heading'], [])
        self.assertNotIn('sec-sample', ir_base['objects']['ids'])
        self.assertNotIn('sec-sample', ir_img['objects']['ids'])

    def test_studio_main_preserves_no_browser_and_require_project_location(self):
        captured = {}

        class FakeServer:
            def __init__(self, addr, project, workspace, require_project_location=False):
                captured['addr'] = addr
                captured['require_project_location'] = require_project_location
                self.server_port = 49152
                self.workspace = workspace or project.parent
                self.project = project

            def serve_forever(self):
                raise KeyboardInterrupt

            def server_close(self):
                captured['closed'] = True

        with patch.object(studio, 'StudioServer', FakeServer), \
             patch.object(studio.webbrowser, 'open') as mock_open, \
             patch.object(sys, 'stdout', new_callable=io.StringIO) as output, \
             patch.object(sys, 'argv', ['studio.py', '--port', '0', '--no-browser']):
            studio.main()
        self.assertEqual(captured['addr'], ('127.0.0.1', 0))
        self.assertIn('http://127.0.0.1:49152', output.getvalue())
        self.assertTrue(captured['require_project_location'])
        self.assertTrue(captured.get('closed'))
        mock_open.assert_not_called()

    def test_fast_preflight_json_escaped_footnote_and_astral_nested_fence_offsets(self):
        with tempfile.TemporaryDirectory(prefix='hrs-fp-edge-') as tmp:
            root = Path(tmp)
            # 1. JSON-escaped `[^unit]` inside enhanced report-table must be detected.
            md_json_fn = root / 'json_fn.md'
            md_json_fn.write_text(
                '# Report\n\n```report-table\n'
                '{"schema":"report-table-v1","id":"tbl-1","caption":"Cap","rows":['
                '[{"text":"Col","rowspan":1,"colspan":1}],'
                '[{"text":"Value \\u005b^unit]","rowspan":1,"colspan":1}]'
                ']}\n```\n',
                encoding='utf-8',
            )
            res_fn = fast_preflight.check_fast(md_json_fn, render_profile='engineering')
            self.assertFalse(res_fn['valid'])
            self.assertEqual([d['code'] for d in res_fn['diagnostics']], ['UNDEFINED_FOOTNOTE'])
            self.assertIn('unit', res_fn['diagnostics'][0]['message'])

            # 2. Astral char (`🧪`) inside a masked blockquote code fence must not shift
            #    subsequent UTF-16 diagnostic ranges in the same Markdown block (both LF and CRLF).
            for nl in ('\n', '\r\n'):
                doc_text = f'# Report{nl}{nl}> ```txt{nl}> 🧪{nl}> ```{nl}> Price is $25 today.{nl}'
                md_astral = root / ('astral_crlf.md' if nl == '\r\n' else 'astral_lf.md')
                md_astral.write_bytes(doc_text.encode('utf-8'))
                res_price = fast_preflight.check_fast(md_astral, render_profile='free')
                currency_diags = [d for d in res_price['diagnostics'] if d['code'] == 'UNESCAPED_CURRENCY']
                self.assertEqual(len(currency_diags), 1)
                d0 = currency_diags[0]
                u16 = doc_text.encode('utf-16-le')
                sliced = u16[d0['start'] * 2:d0['end'] * 2].decode('utf-16-le')
                self.assertEqual(sliced, '$25')

    def test_studio_server_static_cache_keepalive_and_queue_size(self):
        self.assertGreaterEqual(studio.StudioServer.request_queue_size, 256)
        with tempfile.TemporaryDirectory(prefix='hrs-static-ka-') as tmp:
            base = Path(tmp)
            proj = base / 'project'
            proj.mkdir()
            (proj / 'report.md').write_text('# Demo\n', encoding='utf-8')
            # Verify stat-validated cache reflects live edits immediately
            sample = base / 'sample.js'
            sample.write_bytes(b'const v = 1;\n')
            server = studio.StudioServer(('127.0.0.1', 0), proj, base / 'ws')
            try:
                raw1, etag1 = server.read_static_cached(sample)
                self.assertEqual(raw1, b'const v = 1;\n')
                sample.write_bytes(b'const v = 22;\n')
                raw2, etag2 = server.read_static_cached(sample)
                self.assertEqual(raw2, b'const v = 22;\n')
                self.assertNotEqual(etag1, etag2)

                # Verify real HTTP/1.1 persistent reuse on static GETs + Connection: close on /api/health
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
                try:
                    conn.request('GET', '/web/external_links.js')
                    r1 = conn.getresponse()
                    b1 = r1.read()
                    self.assertEqual(r1.status, 200)
                    self.assertEqual(r1.getheader('Connection').lower(), 'keep-alive')
                    etag = r1.getheader('ETag')
                    sock1 = conn.sock

                    # Second static request reuses the exact same TCP socket and gets 304 on ETag match
                    conn.request('GET', '/web/external_links.js', headers={'If-None-Match': etag})
                    r2 = conn.getresponse()
                    r2.read()
                    self.assertEqual(r2.status, 304)
                    self.assertIs(conn.sock, sock1)
                    self.assertEqual(r2.getheader('Connection').lower(), 'keep-alive')

                    # API route closes cleanly without lingering keep-alive sockets
                    conn.request('GET', '/api/health')
                    r3 = conn.getresponse()
                    body3 = json.loads(r3.read().decode('utf-8'))
                    self.assertEqual(r3.status, 200)
                    self.assertTrue(body3['ok'])
                    self.assertEqual(r3.getheader('Connection').lower(), 'close')
                finally:
                    conn.close()
                    server.shutdown()
                    thread.join(timeout=5)
            finally:
                server.server_close()


if __name__ == '__main__':
    unittest.main(verbosity=2)
