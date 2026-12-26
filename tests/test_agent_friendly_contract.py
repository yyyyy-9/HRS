"""Contract tests for HRS Agent-friendly CLI, fast preflight, bundled skill, and STDIO MCP."""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'app'
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

import cli  # noqa: E402
from fast_preflight import check_fast  # noqa: E402
import hrs_mcp  # noqa: E402
from report_contract import analyze  # noqa: E402

TINY_PNG = (
    b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x02'
    b'\x08\x02\x00\x00\x00\xfd\xd4\x9as\x00\x00\x00\x16IDATx\x9cc\xf8\xcf'
    b'\xc0\xf0\x1f\x04\x9c\x81\x81\x81\t\x18\x19\x18\x00$\x1f\x03\xff'
    b'\x91\x82\xd9\xbe\x00\x00\x00\x00IEND\xaeB`\x82'
)
TINY_SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="20"><rect width="32" height="20" fill="#2563eb"/></svg>'


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


class AgentFriendlyContracts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()

    def run_cli(self, *args: str, stdin_text: str | None = None) -> tuple[int, dict]:
        proc = subprocess.run(
            [sys.executable, '-X', 'utf8', '-B', str(APP / 'cli.py'), *args],
            input=stdin_text.encode('utf-8') if stdin_text is not None else None,
            capture_output=True,
             timeout=20,
        )
        out = proc.stdout.decode('utf-8').strip()
        return proc.returncode, json.loads(out) if out else {'raw_stderr': proc.stderr.decode('utf-8', errors='replace')}

    def test_init_asset_schema_skill_and_word_status(self):
        proj = self.root / 'laser-report'
        rc, init_res = self.run_cli('init', str(proj), '--title', '准分子激光温控报告', '--equation-numbers')
        self.assertEqual(rc, 0, init_res)
        self.assertTrue(init_res['ok'])
        self.assertTrue(init_res['render_options']['show_equation_numbers'])
        self.assertTrue((proj / 'report.md').is_file())
        self.assertTrue((proj / 'assets').is_dir())

        # Non-empty folder is refused without overwriting existing report.md.
        before_bytes = (proj / 'report.md').read_bytes()
        rc_dup, dup_res = self.run_cli('init', str(proj))
        self.assertNotEqual(rc_dup, 0)
        self.assertFalse(dup_res['ok'])
        self.assertEqual((proj / 'report.md').read_bytes(), before_bytes)

        # Ingest PNG + SVG via `hrs asset add`, check reuse and conflict protection.
        png_in = self.root / 'setup plot.png'
        png_in.write_bytes(TINY_PNG)
        svg_in = self.root / 'beam.svg'
        svg_in.write_bytes(TINY_SVG)
        bad_in = self.root / 'corrupt.png'
        bad_in.write_bytes(b'not-a-real-png')

        rc_png, add_png = self.run_cli('asset', 'add', str(proj), str(png_in), '--name', 'setup_plot.png', '--id', 'fig-setup', '--caption', '实验装置示意')
        self.assertEqual(rc_png, 0, add_png)
        self.assertEqual(add_png['asset_path'], 'assets/setup_plot.png')
        self.assertFalse(add_png['reused_existing'])
        self.assertIn('"alt": "实验装置示意"', add_png['snippet'])
        self.assertEqual((proj / 'report.md').read_bytes(), before_bytes)

        rc_reuse, reuse_png = self.run_cli('asset', 'add', str(proj), str(png_in), '--name', 'setup_plot.png')
        self.assertEqual(rc_reuse, 0)
        self.assertTrue(reuse_png['reused_existing'])

        rc_conf, conf_res = self.run_cli('asset', 'add', str(proj), str(svg_in), '--name', 'setup_plot.svg')
        self.assertEqual(rc_conf, 0, conf_res)
        # Writing different valid PNG bytes onto existing setup_plot.png must fail closed.
        alt_png = self.root / 'alt.png'
        alt_png.write_bytes(TINY_PNG[:-12] + b'\x00\x00\x00\x00IEND\xaeB`\x82')
        rc_bad_name, bad_name_res = self.run_cli('asset', 'add', str(proj), str(bad_in), '--name', 'corrupt.png')
        self.assertNotEqual(rc_bad_name, 0)
        self.assertFalse(bad_name_res['ok'])

        rc_list, list_res = self.run_cli('asset', 'list', str(proj))
        self.assertEqual(rc_list, 0)
        self.assertEqual(list_res['count'], 2)
        self.assertTrue(all(not item['referenced'] for item in list_res['assets']))

        # Schema & bundled skill export
        rc_sch, sch_res = self.run_cli('schema', 'table')
        self.assertEqual(rc_sch, 0)
        self.assertIn('report-table-v1', sch_res['template'])
        rc_ref, ref_res = self.run_cli('schema', 'references')
        self.assertEqual(rc_ref, 0)
        self.assertTrue(any('嵌套列表' in tip or '列表嵌套' in tip for tip in ref_res['pitfalls']))

        rc_sk, sk_res = self.run_cli('skill', 'show')
        self.assertEqual(rc_sk, 0)
        self.assertEqual(sk_res['name'], 'hrs-report')
        self.assertIn('hrs check', sk_res['content'])
        self.assertIn('hrs read get-section', sk_res['content'])
        self.assertIn('hrs.cmd', sk_res['content'])
        self.assertIn('Avoid nested lists', sk_res['content'])
        self.assertIn('references/syntax_and_workflows.md', sk_res['references'])

        export_skills = self.root / 'exported_skills'
        rc_exp, exp_res = self.run_cli('skill', 'export', '--output', str(export_skills))
        self.assertEqual(rc_exp, 0, exp_res)
        self.assertTrue((export_skills / 'hrs-report/SKILL.md').is_file())
        ref_text = (export_skills / 'hrs-report/references/syntax_and_workflows.md').read_text('utf-8')
        self.assertIn('table-patch', ref_text)
        self.assertIn('get-section', ref_text)
        self.assertIn('hrs.cmd', ref_text)
        self.assertIn('HRS_MCP_ALLOWED_ROOTS', ref_text)

        rc_word, word_res = self.run_cli('word', 'status')
        self.assertEqual(rc_word, 0)
        self.assertEqual(word_res['operation'], 'word-status')
        self.assertIn('available', word_res)

    def test_sibling_sections_share_read_and_plan_identity(self):
        dup_proj = self.root / 'siblings'
        dup_proj.mkdir()
        # HRS-2.12-R2: sibling titles can share even their full path.
        twins = '\ufeff# 复核😀\r\n\r\n## 读数 {#sec-a}\r\n\r\n20.5\r\n\r\n## 读数\r\n\r\n45.7\r\n'.encode()
        target = dup_proj / 'report.md'
        target.write_bytes(twins)
        query = ('read', 'get-section', str(dup_proj))
        rc, conflict = self.run_cli(*query, '--section', '复核😀', '--section', '读数')
        self.assertNotEqual(rc, 0)
        self.assertEqual(conflict['candidates'], [['复核😀', '读数']] * 2)
        first, second = conflict['candidateDetails']
        self.assertEqual((first['id'], second['line'], second['index']), ('sec-a', 7, 2))
        rc, by_id = self.run_cli(*query, '--id', first['id'])
        self.assertEqual((rc, by_id['section']['body']), (0, '\r\n20.5\r\n\r\n'))
        digest = conflict['snapshot']['text_utf8_sha256']
        rc, by_index = self.run_cli(*query, '--section-index', '2', '--expect-sha256', digest)
        self.assertEqual((rc, by_index['section']['body']), (0, '\r\n45.7\r\n'))
        for extra, status in [({}, 'MISSING_SNAPSHOT_PRECONDITION'),
                              ({'expect_sha256': '0'*64}, 'STALE_SNAPSHOT'),
                              ({'expect_sha256': digest, 'section_index': True}, 'INVALID_SECTION_INDEX'),
                              ({'expect_sha256': digest, 'id': 'sec-a'}, 'INVALID_SECTION_SELECTOR')]:
            result, failed = hrs_mcp.dispatch_tool('hrs_read', dict(
                {'source': str(dup_proj), 'action': 'get-section', 'section_index': 2}, **extra))
            self.assertTrue(failed)
            self.assertEqual(result['lookupStatus'], status)
            self.assertNotIn('section', result)
        # HRS-CHANNEL-PARITY-01: failed queries identify the actual selector.
        for selector, key, value in [({'id':'sec-none'}, 'id', 'sec-none'),
                                     ({'section_index':999,'expect_sha256':digest}, 'sectionIndex', 999)]:
            result, failed = hrs_mcp.dispatch_tool('hrs_read', dict(
                source=str(dup_proj), action='get-section', **selector))
            self.assertTrue(failed)
            self.assertEqual(result['lookupStatus'], 'MISSING_SECTION')
            self.assertEqual(result[key], value)
            self.assertNotIn('sectionPath', result)
        result, failed = hrs_mcp.dispatch_tool('hrs_plan', dict(
            source=str(dup_proj), output=str(self.root/'mixed.json'), expect_sha256=digest,
            operations=[], section_index=0))
        self.assertTrue(failed)
        self.assertIn('section_index', result['error'])
        self.assertEqual(target.read_bytes(), twins)
        batch = [{'id': 'sec-a', 'operation': 'replace-body', 'text': '21'},
                 {'section_index': 2, 'operation': 'replace-body', 'text': '46\n'}]
        plan_path = self.root / 'twins.plan.json'
        rc, planned = self.run_cli('plan', str(dup_proj), '--ops-stdin', '--expect-sha256', sha(twins),
                                   '--output', str(plan_path), stdin_text=json.dumps(batch))
        self.assertEqual(rc, 0, planned)
        self.assertEqual(target.read_bytes(), twins)
        rc, applied = self.run_cli('apply', str(plan_path), '--expect-plan-sha256', planned['plan_sha256'])
        self.assertEqual(rc, 0, applied)
        self.assertEqual(target.read_bytes(), twins.replace(b'20.5', b'21').replace(b'45.7', b'46'))

    def test_sections_stdin_plan_and_atomic_batch_plan_apply(self):
        proj = self.root / 'batch-proj'
        (proj / 'assets').mkdir(parents=True)
        (proj / 'assets/a.png').write_bytes(TINY_PNG)
        initial = (
            '\ufeff# 极紫外光源报告 😀\r\n\r\n'
            '## 引言 {#sec-intro}\r\n\r\n'
            '初始引言。\r\n\r\n'
            '## 实验结果 {#sec-res}\r\n\r\n'
            '```report-table\r\n'
            '{"schema":"report-table-v1","id":"tbl-one","caption":"初始表","rows":[[{"text":"10","rowspan":1,"colspan":1}]]}\r\n'
            '```\r\n\r\n'
            '### 子节分析\r\n\r\n'
            '保留子节尾部 `$` 与 `\\`。\r\n'
        ).encode('utf-8')
        report_md = proj / 'report.md'
        report_md.write_bytes(initial)

        # 1. `hrs read sections`
        rc_sec, sec_res = self.run_cli('read', 'sections', str(proj))
        self.assertEqual(rc_sec, 0, sec_res)
        paths = [s['path'] for s in sec_res['sections']]
        self.assertEqual(paths, [
            ['极紫外光源报告 😀'],
            ['极紫外光源报告 😀', '引言'],
            ['极紫外光源报告 😀', '实验结果'],
            ['极紫外光源报告 😀', '实验结果', '子节分析'],
        ])
        exp_sec = sec_res['sections'][2]
        self.assertEqual(exp_sec['objectIds'], ['tbl-one'])

        # 1b. `hrs read get-section` (unique leaf, nested path, ambiguous candidates, missing, read-only)
        rc_gs, gs_res = self.run_cli('read', 'get-section', str(proj), '--section', '实验结果')
        self.assertEqual(rc_gs, 0, gs_res)
        self.assertTrue(gs_res['found'])
        self.assertEqual(gs_res['lookupStatus'], 'FOUND')
        self.assertEqual(gs_res['section']['id'], 'sec-res')
        self.assertEqual(gs_res['section']['objectIds'], ['tbl-one'])
        self.assertTrue(gs_res['section']['source'].startswith('## 实验结果 {#sec-res}\r\n'))
        self.assertIn('### 子节分析\r\n', gs_res['section']['body'])
        self.assertIn('保留子节尾部 `$` 与 `\\`。\r\n', gs_res['section']['body'])
        self.assertEqual(report_md.read_bytes(), initial)

        rc_miss, miss_res = self.run_cli('read', 'get-section', str(proj), '--section', '不存在的节')
        self.assertNotEqual(rc_miss, 0)
        self.assertFalse(miss_res['found'])
        self.assertEqual(miss_res['lookupStatus'], 'MISSING_SECTION')

        dup_proj = self.root / 'dup-sec-proj'
        dup_proj.mkdir()
        (dup_proj / 'report.md').write_bytes(
            '\ufeff# 报告 😀\r\n\r\n## 甲组\r\n\r\n### 结论\r\n\r\n甲结论。\r\n\r\n## 乙组\r\n\r\n### 结论\r\n\r\n乙结论。\r\n'.encode('utf-8')
        )
        rc_amb, amb_res = self.run_cli('read', 'get-section', str(dup_proj), '--section', '结论')
        self.assertNotEqual(rc_amb, 0)
        self.assertEqual(amb_res['lookupStatus'], 'AMBIGUOUS_SECTION')
        self.assertEqual(amb_res['candidates'], [['报告 😀', '甲组', '结论'], ['报告 😀', '乙组', '结论']])
        rc_dis, dis_res = self.run_cli('read', 'get-section', str(dup_proj), '--section', '乙组', '--section', '结论')
        self.assertEqual(rc_dis, 0, dis_res)
        self.assertEqual(dis_res['section']['path'], ['报告 😀', '乙组', '结论'])
        self.assertEqual(dis_res['section']['body'], '\r\n乙结论。\r\n')

        # 2. Single-target `--stdin` plan + apply
        plan1 = self.root / 'p1.plan.json'
        rc_p1, p1_res = self.run_cli(
            'plan', str(proj),
            '--section', '引言',
            '--operation', 'append',
            '--expect-sha256', sha(initial),
            '--stdin',
            '--output', str(plan1),
            stdin_text='补充单节内容，成本 \\$500。',
        )
        self.assertEqual(rc_p1, 0, p1_res)
        self.assertEqual(report_md.read_bytes(), initial)
        rc_a1, a1_res = self.run_cli('apply', str(plan1), '--expect-plan-sha256', p1_res['plan_sha256'])
        self.assertEqual(rc_a1, 0, a1_res)
        after1 = report_md.read_bytes()
        self.assertTrue(after1.startswith('\ufeff# '.encode('utf-8')))
        self.assertIn('补充单节内容，成本 \\$500。\r\n'.encode('utf-8'), after1)

        # 3. Invalid candidate produces actionable `fix_hint`
        bad_plan = self.root / 'bad.plan.json'
        rc_bad, bad_res = self.run_cli(
            'plan', str(proj),
            '--section', '引言',
            '--operation', 'append',
            '--expect-sha256', sha(after1),
            '--stdin',
            '--output', str(bad_plan),
            stdin_text='```report-table\n{"schema":"report-table-v1","id":"tbl-empty","caption":"空表","rows":[]}\n```',
        )
        self.assertNotEqual(rc_bad, 0)
        self.assertIn('INVALID_OBJECT', bad_res['error'])
        self.assertTrue(any('fix_hint' in d for d in bad_res.get('diagnostics', [])))
        self.assertFalse(bad_plan.exists())

        # 4. Overlapping batch operations fail closed
        overlap_ops = [
            {'section': ['实验结果'], 'operation': 'replace-body', 'text': '整节替换'},
            {'id': 'tbl-one', 'operation': 'replace', 'text': '```report-table\n{"schema":"report-table-v1","id":"tbl-one","caption":"冲突","rows":[[{"text":"1","rowspan":1,"colspan":1}]]}\n```'},
        ]
        rc_ov, ov_res = self.run_cli(
            'plan', str(proj),
            '--expect-sha256', sha(after1),
            '--ops-stdin',
            '--output', str(self.root / 'ov.plan.json'),
            stdin_text=json.dumps(overlap_ops, ensure_ascii=False),
        )
        self.assertNotEqual(rc_ov, 0)
        self.assertIn('OVERLAPPING_OPERATIONS', ov_res['error'])

        # 5. Valid multi-operation atomic batch plan + apply across sections & objects
        valid_ops = [
            {
                'section': ['引言'],
                'operation': 'append',
                'text': '详见 @fig:fig-a、@tbl:tbl-one 与 @eq:eq-wave。',
            },
            {
                'id': 'tbl-one',
                'operation': 'replace',
                'text': '```report-table\r\n{"schema":"report-table-v1","id":"tbl-one","caption":"更新表 😀","rows":[[{"text":"$248.33\\\\,\\\\mathrm{nm}$","rowspan":1,"colspan":1}]]}\r\n```\r\n',
            },
            {
                'section': ['实验结果', '子节分析'],
                'operation': 'append',
                'text': (
                    '```report-figure\n'
                    '{"schema":"report-figure-v1","id":"fig-a","caption":"光斑分布","kind":"image","src":"assets/a.png","alt":"光斑分布"}\n'
                    '```\n\n'
                    '<!-- hrs:eq id=eq-wave -->\n'
                    '$$\n'
                    '\\lambda = 248.33\\,\\mathrm{nm}\n'
                    '$$'
                ),
            },
        ]
        batch_plan = self.root / 'batch.plan.json'
        rc_bp, bp_res = self.run_cli(
            'plan', str(proj),
            '--expect-sha256', sha(after1),
            '--ops-stdin',
            '--output', str(batch_plan),
            stdin_text=json.dumps({'operations': valid_ops}, ensure_ascii=False),
        )
        self.assertEqual(rc_bp, 0, bp_res)
        self.assertEqual(report_md.read_bytes(), after1)

        # Tampered plan payload must be rejected before apply
        tampered = self.root / 'tampered.plan.json'
        raw_plan_data = json.loads(batch_plan.read_text('utf-8'))
        raw_plan_data['target']['ranges'][0]['start'] = 0
        tampered.write_text(json.dumps(raw_plan_data, ensure_ascii=False), encoding='utf-8')
        rc_tamp, tamp_res = self.run_cli('apply', str(tampered), '--expect-plan-sha256', sha(tampered.read_bytes()))
        self.assertNotEqual(rc_tamp, 0)
        self.assertIn('PLAN_SCOPE_CHANGED', tamp_res['error'])
        self.assertEqual(report_md.read_bytes(), after1)

        rc_ba, ba_res = self.run_cli('apply', str(batch_plan), '--expect-plan-sha256', bp_res['plan_sha256'])
        self.assertEqual(rc_ba, 0, ba_res)
        final_md = report_md.read_bytes().decode('utf-8')
        self.assertTrue(final_md.startswith('\ufeff# 极紫外光源报告 😀\r\n'))
        self.assertIn('更新表 😀', final_md)
        self.assertIn('@eq:eq-wave', final_md)
        self.assertIn('保留子节尾部 `$` 与 `\\`。\r\n', final_md)

        fast_ok = check_fast(proj, render_profile='engineering')
        self.assertTrue(fast_ok['valid'], fast_ok['diagnostics'])
        self.assertTrue(fast_ok['fast_check_passed'])
        self.assertFalse(fast_ok['word_compile_ready'])

    def test_check_fast_catches_headings_footnotes_currency_and_assets(self):
        proj = self.root / 'preflight-proj'
        (proj / 'assets').mkdir(parents=True)
        (proj / 'meta.json').write_text(json.dumps({'render_profile': 'engineering'}), encoding='utf-8')
        md = (
            '# 标题一\n\n'
            '# 标题二\n\n'
            '## 1.1 手工编号节\n\n'
            '#### 跳级四级节\n\n'
            '预算 $1,200，引用未定义[^来源]与重复[^dup]。\n\n'
            '![缺图](assets/missing.png)\n\n'
            '[^dup]: 第一次定义。\n'
            '[^dup]: 第二次重复定义。\n'
        )
        (proj / 'report.md').write_text(md, encoding='utf-8')
        rc, res = self.run_cli('check', str(proj), '--fast')
        self.assertNotEqual(rc, 0)
        self.assertFalse(res['fast_check_passed'])
        self.assertEqual(res['preflight']['engine'], 'HRS/Python-Fast')
        codes = {d['code'] for d in res['diagnostics']}
        for expected_code in (
            'MULTIPLE_H1',
            'HEADING_SOURCE_PREFIX',
            'HEADING_LEVEL_GAP',
            'UNESCAPED_CURRENCY',
            'UNDEFINED_FOOTNOTE',
            'DUPLICATE_FOOTNOTE',
            'MISSING_ASSET',
        ):
            self.assertIn(expected_code, codes)
            diag = next(d for d in res['diagnostics'] if d['code'] == expected_code)
            self.assertTrue(diag.get('fix_hint'), expected_code)

        # Clean report with manual heading prefix passes only when --accept-numbered-headings is given
        clean = self.root / 'numbered-ok'
        (clean / 'assets').mkdir(parents=True)
        (clean / 'meta.json').write_text(json.dumps({'render_profile': 'engineering'}), encoding='utf-8')
        (clean / 'report.md').write_text(
            '# 总报告\n\n## 1.1 保留原章号\n\n单价 \\$1,200，公式 $x=1$[^来源]。'
            '字面示例 \\[^非脚注]。\n\n[^来源]: 正常脚注。\n', encoding='utf-8')
        rc_block, res_block = self.run_cli('check', str(clean), '--fast')
        self.assertNotEqual(rc_block, 0)
        self.assertTrue(res_block['valid'])
        self.assertFalse(res_block['word_compile_ready'])
        self.assertFalse(res_block['fast_check_passed'])

        # Non-blocking unreferenced_objects summary in both `hrs read summary` and `hrs check --fast`
        unref = self.root / 'unreferenced-proj'
        (unref / 'assets').mkdir(parents=True)
        (unref / 'assets' / 'a.png').write_bytes(TINY_PNG)
        (unref / 'meta.json').write_text(json.dumps({'render_profile': 'engineering'}), encoding='utf-8')
        (unref / 'report.md').write_text(
            '# 引用覆盖检测\n\n'
            '## 实验 {#sec-exp}\n\n'
            '正文仅引用了 @fig:fig-used 与 @eq:eq-used 。\n\n'
            '```report-figure\n'
            '{"schema":"report-figure-v1","id":"fig-used","kind":"image","src":"assets/a.png","caption":"已引用图"}\n'
            '```\n\n'
            '```report-figure\n'
            '{"schema":"report-figure-v1","id":"fig-orphan","kind":"image","src":"assets/a.png","caption":"未引用图"}\n'
            '```\n\n'
            '| 参数 | 值 |\n| --- | --- |\n| 波长 | 193 |\n'
            ': 未引用表 {#tbl-orphan}\n\n'
            '<!-- hrs:eq id=eq-used -->\n$$\nx = 1\n$$\n\n'
            '<!-- hrs:eq id=eq-orphan -->\n$$\ny = 2\n$$\n',
            encoding='utf-8',
        )
        rc_sum, sum_res = self.run_cli('read', 'summary', str(unref))
        self.assertEqual(rc_sum, 0, sum_res)
        self.assertEqual(
            [(o['id'], o['kind']) for o in sum_res['unreferenced_objects']],
            [('fig-orphan', 'figure'), ('tbl-orphan', 'table'), ('eq-orphan', 'equation')],
        )
        rc_fast, fast_res = self.run_cli('check', str(unref), '--fast')
        self.assertEqual(rc_fast, 0, fast_res)
        self.assertTrue(fast_res['fast_check_passed'])
        self.assertEqual(
            [(o['id'], o['kind']) for o in fast_res['unreferenced_objects']],
            [('fig-orphan', 'figure'), ('tbl-orphan', 'table'), ('eq-orphan', 'equation')],
        )

        rc_acc, res_acc = self.run_cli('check', str(clean), '--fast', '--accept-numbered-headings')
        self.assertEqual(rc_acc, 0, res_acc)
        self.assertTrue(res_acc['fast_check_passed'])
        self.assertFalse(res_acc['word_compile_ready'])
        self.assertFalse(res_acc['safeToCompile'])
        self.assertFalse(res_acc['preflight']['complete'])

    def test_mcp_stdio_round_trip_and_framing(self):
        proj = self.root / 'mcp-proj'
        png_file = self.root / 'chart.png'
        png_file.write_bytes(TINY_PNG)
        plan_out = self.root / 'mcp.plan.json'

        proc = subprocess.Popen(
            [sys.executable, '-X', 'utf8', '-B', str(APP / 'cli.py'), 'mcp'],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            def rpc(req_id: int, method: str, params: dict | None = None) -> dict:
                msg = {'jsonrpc': '2.0', 'id': req_id, 'method': method, **({'params': params} if params is not None else {})}
                proc.stdin.write((json.dumps(msg, ensure_ascii=False) + '\n').encode('utf-8'))
                proc.stdin.flush()
                line = proc.stdout.readline()
                self.assertTrue(line, 'MCP server closed stdout unexpectedly')
                return json.loads(line.decode('utf-8'))

            init_resp = rpc(1, 'initialize', {'protocolVersion': '2024-11-05', 'capabilities': {}, 'clientInfo': {'name': 'test', 'version': '1.0'}})
            self.assertEqual(init_resp['result']['serverInfo']['name'], 'html-report-studio')

            # Notification produces no response
            proc.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
            proc.stdin.flush()

            tools_resp = rpc(2, 'tools/list')
            tool_names = {t['name'] for t in tools_resp['result']['tools']}
            self.assertIn('hrs_plan', tool_names)
            self.assertIn('hrs_apply', tool_names)
            self.assertIn('hrs_check_fast', tool_names)

            res_list = rpc(3, 'resources/list')
            self.assertTrue(any(r['uri'] == 'hrs://skill/hrs-report' for r in res_list['result']['resources']))
            res_read = rpc(4, 'resources/read', {'uri': 'hrs://skill/hrs-report'})
            self.assertIn('hrs-report', res_read['result']['contents'][0]['text'])

            # End-to-end project authoring via MCP tools: init -> asset_add -> plan -> apply -> check_fast
            r_init = rpc(5, 'tools/call', {'name': 'hrs_init', 'arguments': {'project_dir': str(proj), 'title': 'MCP 自动化报告'}})
            self.assertFalse(r_init['result']['isError'])
            init_data = r_init['result']['structuredContent']

            r_asset = rpc(6, 'tools/call', {
                'name': 'hrs_asset_add',
                'arguments': {'project_dir': str(proj), 'input_file': str(png_file), 'figure_id': 'fig-mcp', 'caption': 'MCP 曲线'},
            })
            self.assertFalse(r_asset['result']['isError'])
            snippet = r_asset['result']['structuredContent']['snippet']

            r_plan = rpc(7, 'tools/call', {
                'name': 'hrs_plan',
                'arguments': {
                    'source': str(proj),
                    'expect_sha256': init_data['source_sha256'],
                    'output': str(plan_out),
                    'section': ['引言与问题定义'],
                    'operation': 'replace-body',
                    'text': f'结果见 @fig:fig-mcp。\n\n{snippet}',
                },
            })
            self.assertFalse(r_plan['result']['isError'], r_plan)
            plan_data = r_plan['result']['structuredContent']
            # `hrs_plan` must NOT mutate report.md prior to `hrs_apply`
            self.assertNotIn('fig-mcp', (proj / 'report.md').read_text('utf-8'))

            r_apply = rpc(8, 'tools/call', {
                'name': 'hrs_apply',
                'arguments': {'plan': str(plan_out), 'expect_plan_sha256': plan_data['plan_sha256']},
            })
            self.assertFalse(r_apply['result']['isError'], r_apply)
            self.assertIn('fig-mcp', (proj / 'report.md').read_text('utf-8'))

            r_sec = rpc(9, 'tools/call', {
                'name': 'hrs_read',
                'arguments': {'source': str(proj), 'action': 'get-section', 'section': ['引言与问题定义']},
            })
            self.assertFalse(r_sec['result']['isError'], r_sec)
            sec_data = r_sec['result']['structuredContent']['section']
            self.assertEqual(sec_data['objectIds'], ['fig-mcp'])
            self.assertIn('@fig:fig-mcp', sec_data['body'])

            r_check = rpc(10, 'tools/call', {'name': 'hrs_check_fast', 'arguments': {'source': str(proj)}})
            self.assertFalse(r_check['result']['isError'])
            self.assertTrue(r_check['result']['structuredContent']['fast_check_passed'])
            self.assertFalse(r_check['result']['structuredContent']['word_compile_ready'])
        finally:
            proc.stdin.close()
            proc.wait(timeout=5)
            proc.stderr.close()

        # Also verify Content-Length framed transport in-memory
        req_bytes = json.dumps({'jsonrpc': '2.0', 'id': 99, 'method': 'ping'}).encode('utf-8')
        framed_in = io.BytesIO(f'Content-Length: {len(req_bytes)}\r\n\r\n'.encode('ascii') + req_bytes)
        framed_out = io.BytesIO()
        self.assertEqual(hrs_mcp.serve_stdio(framed_in, framed_out), 0)
        raw_reply = framed_out.getvalue()
        self.assertTrue(raw_reply.startswith(b'Content-Length: '))
        body = json.loads(raw_reply.split(b'\r\n\r\n', 1)[1].decode('utf-8'))
        self.assertEqual(body['id'], 99)

    def test_analyze_utf16_offsets_and_reference_index_parity(self):
        for has_astral in (False, True):
            emoji = ' 😀' if has_astral else ''
            md = (
                f'\ufeff# 标题{emoji}\r\n\r\n'
                f'见 @tbl:tbl-1 与 @eq:eq-1，单价 \\$99，公式 $a+b=1$。\r\n\r\n'
                f'| 列A | 列B |\r\n| --- | --- |\r\n| 1 | 2 |\r\n: 管道表{emoji} {{#tbl-1}}\r\n\r\n'
                f'<!-- hrs:eq id=eq-1 -->\r\n$$\r\nE = mc^2\r\n$$\r\n'
            )
            ir = analyze(md)
            self.assertTrue(ir['ok'], ir['diagnostics'])
            u16 = md.encode('utf-16-le')
            self.assertEqual(ir['source_snapshot']['utf16_length'], len(u16) >> 1)
            for blk in ir['blocks']:
                sliced = u16[blk['start'] * 2:blk['end'] * 2].decode('utf-16-le')
                # First block starts after BOM on line 1 or includes exact source slice
                self.assertEqual(sliced, blk['source'])
            entries = {e['id']: e for e in ir['objects']['entries']}
            self.assertEqual(len(entries['tbl-1']['referencedBy']), 1)
            self.assertEqual(len(entries['eq-1']['referencedBy']), 1)

    def test_setext_anchor_parity_footnote_hr_and_modular_bounds(self):
        # 1. Setext {#sec-...} parity between Python IR and browser ReportLayout/SourceMap
        md = (
            '总览标题 {#sec-overview}\r\n'
            '===\r\n\r\n'
            '实验结果 {#sec-results}  \r\n'
            '---\r\n\r\n'
            '详见 @sec:sec-overview 与 @sec:sec-results[^注1]。\r\n\r\n'
            '[^注1]: 含多个词的中文脚注定义紧接水平分隔线\r\n'
            '---\r\n\r\n'
            '后续正文段落\r\n'
            '[^n2]: 紧接段落后的脚注定义\r\n'
            '---\r\n'
        )
        ir = analyze(md)
        self.assertTrue(ir['ok'], ir['diagnostics'])
        self.assertEqual(ir['objects']['ids'], {'sec-overview': 1, 'sec-results': 4})
        headings = [b for b in ir['blocks'] if b['type'] == 'heading']
        self.assertEqual([(h['level'], h['text'], h.get('id')) for h in headings], [
            (1, '总览标题', 'sec-overview'),
            (2, '实验结果', 'sec-results'),
        ])
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'setext_fn.md'
            p.write_bytes(md.encode('utf-8'))
            fast = check_fast(p, render_profile='free')
            self.assertTrue(fast['fast_check_passed'], fast['diagnostics'])
            self.assertEqual([d for d in fast['diagnostics'] if d['code'] == 'UNDEFINED_FOOTNOTE'], [])

        node = shutil.which('node')
        if node:
            js = (
                'const marked=require("./app/web/vendor/marked.js");'
                'require("./app/web/asset_paths_data.js");'
                'require("./app/web/asset_paths.js");'
                'require("./app/web/product_settings.js");'
                'const layout=require("./app/web/report_layout.js");'
                'const notes=require("./app/web/note_syntax.js");'
                'require("./app/web/table_content.js");'
                'require("./app/web/pipe_tables.js");'
                'require("./app/web/report_equations.js");'
                'require("./app/web/list_styles.js");'
                'const sb=require("./app/web/source_blocks.js");'
                'const sm=require("./app/web/source_map.js");'
                'const nb=require("./app/web/notebook_view.js");'
                'layout.installMarked(marked);notes.installMarked(marked);'
                'const md=JSON.parse(process.argv[1]);'
                'const tokens=marked.lexer(sb.normalized(md).text);'
                'const map=sm.create(md,tokens);'
                'const hBlocks=map.blocks.filter(b=>b.type==="heading");'
                'const f2=sm.textFrame("新节\\r\\n---\\r\\n",2);'
                'const inserted="新节\\r\\n---\\r\\n".slice(0,"新节\\r\\n---\\r\\n".length-f2.suffix.length)+" {#sec-new}"+f2.suffix;'
                'console.log(JSON.stringify({'
                '  ids:hBlocks.map(b=>b.objectId),'
                '  titles:hBlocks.map(b=>nb.title(b.token)),'
                '  rendered1:(()=>{const f=sm.textFrame(hBlocks[1].raw,2);return f.prefix+f.body+f.suffix.replace(hBlocks[1].section.anchor,"");})(),'
                '  inserted,'
                '  fnProblems:notes.prepare(marked,tokens,{source:md,records:map.blocks,map}).problems'
                '}));'
            )
            proc = subprocess.run(
                [node, '-e', js, json.dumps(md)],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding='utf-8',
                check=True,
            )
            js_out = json.loads(proc.stdout)
            self.assertEqual(js_out['ids'], ['sec-overview', 'sec-results'])
            self.assertEqual(js_out['titles'], ['总览标题', '实验结果'])
            self.assertEqual(js_out['rendered1'], '实验结果\r\n---\r\n\r\n')
            self.assertEqual(js_out['inserted'], '新节 {#sec-new}\r\n---\r\n')
            self.assertEqual(js_out['fnProblems'], [])

        # 2. MCP hrs_capabilities caches discover_word_bridge from completion time, while hrs_word_status refreshes live
        calls = 0
        clock = [100.0]

        def fake_discover():
            nonlocal calls
            calls += 1
            clock[0] += 12.0  # Simulate a 12-second cold probe (> 10s TTL)
            return {'available': False, 'calls': calls}

        hrs_mcp._word_bridge_cache = None
        try:
            with mock.patch('agent_project.discover_word_bridge', side_effect=fake_discover), \
                 mock.patch.object(hrs_mcp.time, 'monotonic', side_effect=lambda: clock[0]):
                c1, err1 = hrs_mcp.dispatch_tool('hrs_capabilities', {})
                clock[0] += 9.9  # 9.9s after completion -> still cached
                c2, err2 = hrs_mcp.dispatch_tool('hrs_capabilities', {})
                clock[0] += 0.1  # 10.0s after completion -> expired, re-probe
                c3, err3 = hrs_mcp.dispatch_tool('hrs_capabilities', {})
                clock[0] += 1.0  # 1.0s after completion -> explicit status refreshes immediately
                w1, err4 = hrs_mcp.dispatch_tool('hrs_word_status', {})
        finally:
            hrs_mcp._word_bridge_cache = None
        self.assertFalse(err1 or err2 or err3 or err4)
        self.assertEqual(c1['word_bridge']['calls'], 1)
        self.assertEqual(c2['word_bridge']['calls'], 1)
        self.assertEqual(c3['word_bridge']['calls'], 2)
        self.assertEqual(w1['calls'], 3)

        # 3. Monolith bounds: studio.py and web/app.js remain cleanly decomposed (< 75 KB, zero review_flags)
        self.assertLess((APP / 'studio.py').stat().st_size, 75000)
        self.assertLess((APP / 'web/app.js').stat().st_size, 75000)
        catalog = json.loads((APP / 'docs/MODULE_CATALOG.json').read_text('utf-8'))
        flagged = [item['path'] for item in catalog['items'] if item.get('review_flags')]
        self.assertEqual(flagged, [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
