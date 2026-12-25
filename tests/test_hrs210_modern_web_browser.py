"""HRS-2.10 browser regressions: @page PDF headers/landscape, reference popovers,
dual CSS.highlights, native <dialog>, anchored <details name> menus and @container."""
import re
import struct
import tempfile
import zlib
from pathlib import Path
from browser_support import ManualService, source


def _make_png(w=24, h=16):
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b''.join(b'\x00' + b'\x40\x80\xc0' * w for _ in range(h))
    return (
        b'\x89PNG\r\n\x1a\n'
        + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
        + chunk(b'IDAT', zlib.compress(raw))
        + chunk(b'IEND', b'')
    )


PNG = _make_png()


class HRS210ModernWeb(ManualService):
    def _open_project(self):
        doc_id = next(
            (key for key, path in self.server.registry.mapping.items() if Path(path).resolve() == self.project.resolve()),
            'd' * 32,
        )
        self.server.registry.register(doc_id, self.project)
        self.page.evaluate('id=>ReportStudioProgrammatic.open(id)', doc_id)
        self.page.wait_for_function("document.querySelector('#save-indicator').textContent.includes('已保存')")
        return doc_id

    def test_01_pdf_page_margin_boxes_landscape_tables_and_header_security(self):
        """Exported HTML/PDF emit @page page numbers, safe headers and wide-table landscape."""
        import sys
        app_dir = str(Path(__file__).resolve().parents[1] / 'app')
        if app_dir not in sys.path:
            sys.path.insert(0, app_dir)
        from export_audit import render_pdf
        from studio import audit_export

        self._open_project()
        # 1) Normal report with one narrow 3-col table and one wide 8-col table.
        narrow = '| 参数 | 值 | 单位 |\n| --- | --- | --- |\n| 波长 | 248.33 | nm |\n'
        wide = (
            '| 通道 | 元件 | 曲率半径(mm) | 厚度(mm) | 材料 | 有效口径(mm) | 波前PV(nm) | 备注说明 |\n'
            '| --- | --- | --- | --- | --- | --- | --- | --- |\n'
            '| CH1 | L1 | 125.40 | 14.20 | 熔石英 | 86.0 | 4.2 | 双面镀增透膜 |\n'
        )
        md = (
            '# 光刻物镜测试报告 "A\\B"\n\n'
            '## 第一章\n\n'
            '常规段落。\n\n'
            + narrow
            + '\n: 窄表 {#tbl-narrow}\n\n'
            + wide
            + '\n: 超宽工程参数表 {#tbl-wide}\n'
        )
        source(self.page, md)
        html = self.page.evaluate("() => ReportStudioProgrammatic.exportHTML({sourceMode:'reading'})")
        audit_export(html)
        self.assertIn('@bottom-center{content:"第 " counter(page) " 页 / 共 " counter(pages) " 页"', html)
        self.assertIn('@page hrs-landscape{size:A4 landscape;', html)
        self.assertIn(r'@top-right{content:"光刻物镜测试报告 \"A\\B\""', html)
        # Only the wide 8-column table should get hrs-print-landscape.
        self.assertEqual(html.count('hrs-print-landscape'), 2)  # 1 CSS rule + 1 table wrap class
        self.assertIn('id="object-tbl-wide"', html)

        with tempfile.TemporaryDirectory(prefix='hrs210_pdf_') as tmp:
            html_file = Path(tmp) / 'report.html'
            pdf_file = Path(tmp) / 'report.pdf'
            html_file.write_text(html, encoding='utf8')
            render_pdf(html_file, pdf_file)
            raw = pdf_file.read_bytes()
            boxes = [m.decode('ascii') for m in re.findall(rb'/MediaBox\s*\[[^\]]+\]', raw)]
            self.assertGreaterEqual(len(boxes), 2, boxes)
            # Portrait A4 (~595 x 842) and landscape A4 (~842 x 595) must both appear.
            has_portrait = any(
                float(nums[2]) < float(nums[3])
                for b in boxes
                for nums in [re.findall(r'[0-9.]+', b)]
                if len(nums) == 4
            )
            has_landscape = any(
                float(nums[2]) > float(nums[3])
                for b in boxes
                for nums in [re.findall(r'[0-9.]+', b)]
                if len(nums) == 4
            )
            self.assertTrue(has_portrait and has_landscape, boxes)

        # 2) Pathological H1 containing @import / url(...) / </style> must omit @top-right safely and pass audit_export.
        evil_md = '# 讨论 @import 与 url(http://example.com) 及 </style> 安全\n\n## 正文\n\n安全内容。\n'
        source(self.page, evil_md)
        evil_html = self.page.evaluate("() => ReportStudioProgrammatic.exportHTML({sourceMode:'reading'})")
        audit_export(evil_html)
        self.assertNotIn('@top-right{content:"', evil_html)
        self.assertIn('@bottom-center{content:"第 " counter(page)', evil_html)

    def test_02_reference_and_footnote_hover_popover_in_editor_and_offline_html(self):
        """Hovering xrefs and footnotes opens read-only top-layer popovers in preview and exported HTML."""
        self._open_project()
        assets = self.project / 'assets'
        assets.mkdir(exist_ok=True)
        (assets / 'sample.png').write_bytes(PNG)
        rows = '\n'.join(f'| R{i} | V{i} |' for i in range(1, 7))
        md = (
            '# 悬停预览验证\n\n'
            '## 方法说明 {#sec-method}\n\n'
            '此处介绍测试流程与核心假设。\n\n'
            '参考 @sec:sec-method 、@eq:eq-wave 、@fig:fig-demo 、@tbl:tbl-data 以及注释[^n1]。\n\n'
            '<!-- hrs:eq id=eq-wave -->\n$$\nE = h\\nu\n$$\n\n'
            '```report-figure\n'
            '{"schema":"report-figure-v1","id":"fig-demo","kind":"image","src":"assets/sample.png","caption":"示意样图"}\n'
            '```\n\n'
            '| 项 | 数值 |\n| --- | --- |\n' + rows + '\n'
            ': 六行参数表 {#tbl-data}\n\n'
            '[^n1]: 这是脚注说明内容。\n'
        )
        source(self.page, md)
        self.page.wait_for_selector('#preview-content a.object-xref[href="#object-eq-wave"]')

        # Test at 150% preview zoom as well to ensure anchor positioning tracks scaled layout.
        self.page.locator('#preview-zoom').select_option('150')

        # 1) Equation xref hover -> popover opens with formula SVG and no duplicate IDs.
        self.page.locator('#preview-content a.object-xref[href="#object-eq-wave"]').hover()
        self.page.wait_for_function("document.querySelector('.hrs-ref-popover')?.matches(':popover-open')")
        info = self.page.evaluate("""() => {
            const p = document.querySelector('.hrs-ref-popover');
            const r = p.getBoundingClientRect();
            return {
                head: p.querySelector('.hrs-ref-popover-head')?.textContent,
                hasSvg: !!p.querySelector('svg'),
                dupIds: p.querySelectorAll('[id]').length,
                w: r.width, h: r.height, top: r.top, left: r.left,
                vw: innerWidth, vh: innerHeight,
            };
        }""")
        self.assertEqual(info['head'], '公式')
        self.assertTrue(info['hasSvg'])
        self.assertEqual(info['dupIds'], 0)
        self.assertGreater(info['w'], 20)
        self.assertGreaterEqual(info['left'], -1)
        self.assertLessEqual(info['top'] + info['h'], info['vh'] + 2)
        self.page.keyboard.press('Escape')
        self.page.wait_for_function("!document.querySelector('.hrs-ref-popover')?.matches(':popover-open')")

        # 2) 6-row table hover -> truncates cleanly at 4 rows with summary notice.
        self.page.locator('#preview-content a.object-xref[href="#object-tbl-data"]').hover()
        self.page.wait_for_function("document.querySelector('.hrs-ref-popover')?.matches(':popover-open')")
        self.assertIn('… 共 6 行', self.page.locator('.hrs-ref-popover').inner_text())
        self.page.keyboard.press('Escape')

        # 3) Footnote hover -> strips back-link and shows footnote body.
        self.page.locator('#preview-content a.hrs-note-link:not(.hrs-note-back)').first.hover()
        self.page.wait_for_function("document.querySelector('.hrs-ref-popover')?.matches(':popover-open')")
        fn_text = self.page.locator('.hrs-ref-popover').inner_text()
        self.assertIn('这是脚注说明内容', fn_text)
        self.assertNotIn('↩', fn_text)
        self.page.keyboard.press('Escape')

        # 4) Export standalone HTML and verify hover popover works offline too.
        self.page.locator('#preview-zoom').select_option('100')
        html = self.page.evaluate("() => ReportStudioProgrammatic.exportHTML({sourceMode:'reading'})")
        with tempfile.TemporaryDirectory(prefix='hrs210_offline_') as tmp:
            out = Path(tmp) / 'offline.html'
            out.write_text(html, encoding='utf8')
            tab = self.page.context.new_page()
            try:
                tab.goto(out.resolve().as_uri(), wait_until='domcontentloaded')
                tab.wait_for_selector('a.hrs-note-link:not(.hrs-note-back)')
                tab.locator('a.hrs-note-link:not(.hrs-note-back)').first.hover()
                tab.wait_for_function("document.querySelector('.hrs-ref-popover')?.matches(':popover-open')")
                self.assertIn('这是脚注说明内容', tab.locator('.hrs-ref-popover').inner_text())
            finally:
                tab.close()

    def test_03_native_dialog_anchored_menus_container_queries_and_modern_runtime(self):
        """Native <dialog>, <details name> + CSS Anchor Positioning, @container and scheduler.yield."""
        self._open_project()
        source(self.page, '# 界面现代特性\n\n## 正文\n\n普通段落内容用于测试。\n')

        # 1) Runtime capabilities: native Object.hasOwn and scheduler.yield.
        caps = self.page.evaluate("""() => ({
            nativeHasOwn: Function.prototype.toString.call(Object.hasOwn).includes('[native code]'),
            hasYield: typeof globalThis.scheduler?.yield === 'function',
            anchorScope: CSS.supports('anchor-scope', 'all'),
        })""")
        self.assertTrue(caps['nativeHasOwn'])
        self.assertTrue(caps['hasYield'])
        self.assertTrue(caps['anchorScope'])

        # 2) Native <details name="hrs-top-menu"> mutual exclusion + CSS Anchor Positioning.
        self.page.locator('#menu-open > summary').click()
        self.assertTrue(self.page.locator('#menu-open').evaluate('el => el.open'))
        self.page.locator('#menu-export > summary').click()
        self.assertFalse(self.page.locator('#menu-open').evaluate('el => el.open'))
        self.assertTrue(self.page.locator('#menu-export').evaluate('el => el.open'))
        export_box = self.page.evaluate("""() => {
            const s = document.querySelector('#menu-export > summary').getBoundingClientRect();
            const l = document.querySelector('#menu-export .top-menu-list').getBoundingClientRect();
            return { sBottom: s.bottom, lTop: l.top, lLeft: l.left, lRight: l.right, vw: innerWidth, inlineLeft: document.querySelector('#menu-export .top-menu-list').style.left };
        }""")
        self.assertEqual(export_box['inlineLeft'], '')  # Positioned by CSS Anchor, not inline JS
        self.assertGreaterEqual(export_box['lTop'], export_box['sBottom'] - 1)
        self.assertLessEqual(export_box['lRight'], export_box['vw'] + 2)
        self.page.keyboard.press('Escape')
        self.assertFalse(self.page.locator('#menu-export').evaluate('el => el.open'))

        # 3) Unified toolbar pickers (<details name="hrs-tool-picker">) mutually exclude & anchor cleanly.
        self.page.locator('#heading-picker > summary').click()
        self.assertTrue(self.page.locator('#heading-picker').evaluate('el => el.open'))
        self.page.locator('#highlight-picker > summary').click()
        self.assertFalse(self.page.locator('#heading-picker').evaluate('el => el.open'))
        self.assertTrue(self.page.locator('#highlight-picker').evaluate('el => el.open'))
        hl_box = self.page.locator('#highlight-picker .highlight-menu').bounding_box()
        self.assertIsNotNone(hl_box)
        self.assertGreater(hl_box['width'], 100)
        self.page.keyboard.press('Escape')
        self.assertFalse(self.page.locator('#highlight-picker').evaluate('el => el.open'))

        # 4) Native <dialog>.showModal() stacks above editor modal and Escape cancels cleanly.
        res = self.page.evaluate("""async () => {
            const p = ReportDialogs.confirm('确认测试内容', { title: '原生弹窗测试' });
            const dlg = document.querySelector('dialog.confirm-layer');
            const state = {
                tag: dlg?.tagName,
                open: dlg?.open,
                modal: dlg?.matches(':modal'),
                isOpen: ReportDialogs.isOpen(),
            };
            dlg.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
            const val = await p;
            return { ...state, val, afterOpen: ReportDialogs.isOpen() };
        }""")
        self.assertEqual(res['tag'], 'DIALOG')
        self.assertTrue(res['open'])
        self.assertTrue(res['modal'])
        self.assertTrue(res['isOpen'])
        self.assertFalse(res['val'])
        self.assertFalse(res['afterOpen'])

        # 5) @container adapts narrow preview pane even on a wide 1440px viewport.
        self.page.set_viewport_size({'width': 1440, 'height': 900})
        self.page.evaluate("document.getElementById('edit-layout').style.setProperty('--source-ratio', '70%')")
        narrow_state = self.page.evaluate("""() => {
            const pane = document.getElementById('preview-pane').getBoundingClientRect().width;
            const hint = getComputedStyle(document.getElementById('preview-hint')).display;
            return { pane, hint };
        }""")
        self.assertLess(narrow_state['pane'], 540)
        self.assertEqual(narrow_state['hint'], 'none')

    def test_04_offline_reader_search_highlights_and_collapsible_outline(self):
        """Offline HTML supports full body search (count, prev/next, CSS.highlights, math isolation) and collapsible heading tree."""
        self._open_project()
        md = (
            '# 光刻系统实验报告\n\n'
            '## 第一章 光源标定 {#sec-c1}\n\n'
            '本节测量**中心**波长，并核对跨公式边界：前文$x+y$后文。\n\n'
            '### 1.1 波长漂移 {#sec-c1-1}\n\n'
            '首次记录的波长指标稳定，用于对照后续波长曲线。\n\n'
            '#### 1.1.1 细粒度记录 {#sec-c1-1-1}\n\n'
            '```python\n'
            '# 代码块内的波长示例\n'
            'wavelength = 193.36\n'
            '```\n\n'
            '## 第二章 物镜评估 {#sec-c2}\n\n'
            '### 2.1 误差汇总 {#sec-c2-1}\n\n'
            '最终复核波长与热漂移结果，参见 @sec:sec-c1-1-1 。\n'
        )
        source(self.page, md)
        html = self.page.evaluate("() => ReportStudioProgrammatic.exportHTML({sourceMode:'reading'})")
        with tempfile.TemporaryDirectory(prefix='hrs210_reader_nav_') as tmp:
            out = Path(tmp) / 'reader.html'
            out.write_text(html, encoding='utf8')
            tab = self.page.context.new_page()
            try:
                tab.goto(out.resolve().as_uri(), wait_until='domcontentloaded')
                tab.wait_for_selector('.hrs-reader-links.hrs-reader-has-tree')

                # 1) Direct-child heading anchor invariant preserved & single H1 title has no fold button.
                self.assertEqual(tab.locator('.hrs-reader-links > .hrs-reader-nav-link').count(), 6)
                toggles = tab.locator('.hrs-reader-links > .hrs-reader-outline-toggle')
                self.assertEqual(toggles.count(), 3)  # H2(第一章), H3(1.1), H2(第二章)

                # Collapse 第一章 -> hides 1.1 and 1.1.1 (and 1.1's toggle), keeps 第二章 + 2.1 visible.
                toggles.nth(0).click()
                self.assertEqual(toggles.nth(0).get_attribute('aria-expanded'), 'false')
                self.assertFalse(tab.locator('.hrs-reader-nav-link', has_text='1.1 波长漂移').is_visible())
                self.assertFalse(tab.locator('.hrs-reader-nav-link', has_text='1.1.1 细粒度记录').is_visible())
                self.assertTrue(tab.locator('.hrs-reader-nav-link', has_text='2.1 误差汇总').is_visible())

                # In-article cross-reference jump expands collapsed ancestors in sidebar!
                tab.locator('[data-hrs-reader-root] a.object-xref[href="#object-sec-c1-1-1"]').click()
                self.assertTrue(tab.locator('.hrs-reader-nav-link', has_text='1.1.1 细粒度记录').is_visible())

                # Collapse-all / expand-all toggle works cleanly.
                all_btn = tab.locator('.hrs-reader-outline-all')
                self.assertEqual(all_btn.inner_text(), '全部收起')
                all_btn.click()
                self.assertEqual(all_btn.inner_text(), '全部展开')
                self.assertFalse(tab.locator('.hrs-reader-nav-link', has_text='1.1 波长漂移').is_visible())
                self.assertFalse(tab.locator('.hrs-reader-nav-link', has_text='2.1 误差汇总').is_visible())

                # 2) Search while collapsed reveals matching heading & highlights all body matches via CSS.highlights.
                search = tab.locator('.hrs-reader-search')
                search.fill('波长')
                self.assertTrue(tab.locator('.hrs-reader-nav-link', has_text='1.1 波长漂移').is_visible())
                self.assertFalse(tab.locator('.hrs-reader-search-steps').is_hidden())
                status_0 = tab.locator('.hrs-reader-result').inner_text()
                self.assertIn('正文 6 处', status_0)  # 1 in H3 + 5 in prose/code
                hl_initial = tab.evaluate("() => ({all: CSS.highlights.get('hrs-reader-search-all')?.size || 0, cur: CSS.highlights.get('hrs-reader-search-current')?.size || 0})")
                self.assertEqual(hl_initial, {'all': 6, 'cur': 0})

                # Enter steps forward (1/6 -> 2/6), Shift+Enter wraps/steps backward, Prev/Next buttons match.
                search.press('Enter')
                self.assertIn('正文 1 / 6', tab.locator('.hrs-reader-result').inner_text())
                hl_step1 = tab.evaluate("() => ({all: CSS.highlights.get('hrs-reader-search-all')?.size || 0, cur: CSS.highlights.get('hrs-reader-search-current')?.size || 0})")
                self.assertEqual(hl_step1, {'all': 6, 'cur': 1})
                tab.locator('.hrs-reader-search-step[data-search-step="next"]').click()
                self.assertIn('正文 2 / 6', tab.locator('.hrs-reader-result').inner_text())
                search.press('Shift+Enter')
                self.assertIn('正文 1 / 6', tab.locator('.hrs-reader-result').inner_text())
                tab.locator('.hrs-reader-search-step[data-search-step="prev"]').click()
                self.assertIn('正文 6 / 6', tab.locator('.hrs-reader-result').inner_text())

                # Folding the code block removes its hidden match from active count & highlights.
                tab.locator('.hrs-code-fold').first.click()
                self.assertIn('正文 5 处', tab.locator('.hrs-reader-result').inner_text())
                self.assertEqual(tab.evaluate("() => CSS.highlights.get('hrs-reader-search-all')?.size || 0"), 5)

                # Math boundary isolation: searching across inline $x+y$ yields 0 matches.
                search.fill('前文后文')
                self.assertEqual(tab.locator('.hrs-reader-result').inner_text(), '未找到匹配')
                self.assertTrue(tab.locator('.hrs-reader-search-step[data-search-step="next"]').is_disabled())

                # Cross-inline formatting match: "**中心**波长" matches "中心波长".
                search.fill('中心波长')
                self.assertIn('正文 1 处', tab.locator('.hrs-reader-result').inner_text())

                # Escape clears query, clears highlights, and restores prior collapsed-all state!
                search.press('Escape')
                self.assertEqual(search.input_value(), '')
                self.assertEqual(tab.locator('.hrs-reader-result').inner_text(), '')
                self.assertTrue(tab.locator('.hrs-reader-search-steps').is_hidden())
                self.assertEqual(tab.evaluate("() => CSS.highlights.get('hrs-reader-search-all')?.size || 0"), 0)
                self.assertFalse(tab.locator('.hrs-reader-nav-link', has_text='1.1 波长漂移').is_visible())
                all_btn.click()
                self.assertTrue(tab.locator('.hrs-reader-nav-link', has_text='1.1 波长漂移').is_visible())
            finally:
                tab.close()

    def test_05_object_navigation_reference_counts_and_unreferenced_filter(self):
        """Object sidebar shows live incoming reference counts and supports filtering by 未引用."""
        self._open_project()
        assets = self.project / 'assets'
        assets.mkdir(exist_ok=True)
        (assets / 'demo.png').write_bytes(PNG)
        md = (
            '# 引用统计校验\n\n'
            '## 实验分析\n\n'
            '首次参见 @fig:fig-cited ，再次核对 @fig:fig-cited 与 @eq:eq-cited 及 @tbl:tbl-cited 。\n\n'
            '普通内联图不显示未引用：![普通内联图](assets/demo.png)\n\n'
            '```report-figure\n'
            '{"schema":"report-figure-v1","id":"fig-cited","kind":"image","src":"assets/demo.png","caption":"被引用图"}\n'
            '```\n\n'
            '```report-figure\n'
            '{"schema":"report-figure-v1","id":"fig-orphan","kind":"image","src":"assets/demo.png","caption":"孤立样图"}\n'
            '```\n\n'
            '| 项 | 值 |\n| --- | --- |\n| A | 1 |\n'
            ': 被引用表 {#tbl-cited}\n\n'
            '| 项 | 值 |\n| --- | --- |\n| B | 2 |\n'
            ': 未引用表 {#tbl-orphan}\n\n'
            '<!-- hrs:eq id=eq-cited -->\n$$\na = b + c\n$$\n\n'
            '<!-- hrs:eq id=eq-orphan -->\n$$\nd = e + f\n$$\n'
        )
        source(self.page, md)

        # 1) Figures tab: plain image has no badge, fig-cited shows 引 2, fig-orphan shows 未引用.
        self.page.locator('#nav-kinds button[data-kind=figure]').click()
        self.page.wait_for_selector('#object-list button')
        fig_badges = self.page.evaluate("""() => [...document.querySelectorAll('#object-list button')].map(b => ({
            title: b.querySelector('b')?.textContent || '',
            badge: b.querySelector('.object-ref-badge')?.textContent || null,
            count: b.querySelector('.object-ref-badge')?.dataset.refCount ?? null,
        }))""")
        self.assertEqual(len(fig_badges), 3)
        self.assertIsNone(fig_badges[0]['badge'])
        self.assertEqual(fig_badges[1]['badge'], '引 2')
        self.assertEqual(fig_badges[1]['count'], '2')
        self.assertEqual(fig_badges[2]['badge'], '未引用')
        self.assertEqual(fig_badges[2]['count'], '0')
        self.assertIn('未引用 1', self.page.locator('#nav-filter').get_attribute('placeholder'))

        # Filter by 未引用 isolates fig-orphan cleanly.
        self.page.locator('#nav-filter').fill('未引用')
        self.assertEqual(self.page.locator('#object-list button').count(), 1)
        self.assertIn('孤立样图', self.page.locator('#object-list').inner_text())
        self.page.locator('#nav-filter').fill('')

        # 2) Tables tab: tbl-cited -> 引 1, tbl-orphan -> 未引用.
        self.page.locator('#nav-kinds button[data-kind=table]').click()
        tbl_badges = self.page.evaluate("""() => [...document.querySelectorAll('#object-list button .object-ref-badge')].map(n => n.textContent)""")
        self.assertEqual(tbl_badges, ['引 1', '未引用'])

        # 3) Equations tab: eq-cited -> 引 1, eq-orphan -> 未引用; adding @eq:eq-orphan updates live!
        self.page.locator('#nav-kinds button[data-kind=equation]').click()
        eq_badges = self.page.evaluate("""() => [...document.querySelectorAll('#object-list button .object-ref-badge')].map(n => n.textContent)""")
        self.assertEqual(eq_badges, ['引 1', '未引用'])

        source(self.page, md + '\n补充引用 @eq:eq-orphan 。\n')
        self.page.wait_for_function("""() => [...document.querySelectorAll('#object-list button .object-ref-badge')].map(n => n.textContent).join(',') === '引 1,引 1'""")
        self.assertNotIn('未引用', self.page.locator('#nav-filter').get_attribute('placeholder'))

    def test_06_check_panel_heading_prefix_and_batch_quick_fixes(self):
        """Document check panel strips manual heading prefixes and batch-fixes repeated issues with single undo."""
        self._open_project()
        md = (
            '# 自动章号测试\n\n'
            '## 1.1 引言背景\n\n'
            '第一笔经费 $120 美元。\n\n'
            '### **1.1.1 实验方法** {#sec-method}\n\n'
            '第二笔经费 $250 美元。\n'
            '\n## 2 rpm 稳态转速\n\n## **0.25 mm 狭缝图样** {#sec-slit}\n\n## 248.33 nm 标定结果\n'
        )
        source(self.page, md)
        self.page.locator('#render-profile').select_option('engineering')
        self.page.wait_for_function("document.body.dataset.renderProfile==='engineering'")
        self.page.locator('#btn-validate').click()
        self.page.wait_for_selector('#problem-list button[data-quickfix="HEADING_SOURCE_PREFIX"]')
        self.assertEqual(self.page.locator('#problem-list button[data-quickfix="HEADING_SOURCE_PREFIX"]').count(), 2)
        self.assertEqual(self.page.locator('#problems-batch-actions button[data-batch-quickfix="HEADING_SOURCE_PREFIX"]').inner_text(), '全部去除章号 (2)')
        self.assertEqual(self.page.locator('#problems-batch-actions button[data-batch-quickfix="UNESCAPED_CURRENCY"]').inner_text(), '全部转义 \\$ (2)')

        # Batch strip both manual heading prefixes in one transaction; single undo restores both.
        self.page.locator('#problems-batch-actions button[data-batch-quickfix="HEADING_SOURCE_PREFIX"]').click()
        self.page.wait_for_function("document.querySelector('#markdown').sourceEditor.value.includes('## 引言背景') && document.querySelector('#markdown').sourceEditor.value.includes('### **实验方法** {#sec-method}')")
        # HRS-2.10.1: only the two confirmed prefixes may change.
        self.assertEqual(self.page.evaluate("document.querySelector('#markdown').sourceEditor.value"),
                         md.replace('1.1 引言背景', '引言背景').replace('1.1.1 实验方法', '实验方法'))
        self.page.locator('#btn-undo').click()
        self.page.wait_for_function("document.querySelector('#markdown').sourceEditor.value.includes('## 1.1 引言背景') && document.querySelector('#markdown').sourceEditor.value.includes('### **1.1.1 实验方法** {#sec-method}')")

        # Single-item quick fix strips only the clicked heading.
        self.page.wait_for_selector('#problem-list button[data-quickfix="HEADING_SOURCE_PREFIX"]')
        self.page.locator('#problem-list button[data-quickfix="HEADING_SOURCE_PREFIX"]').first.click()
        self.page.wait_for_function("document.querySelector('#markdown').sourceEditor.value.includes('## 引言背景') && document.querySelector('#markdown').sourceEditor.value.includes('### **1.1.1 实验方法**')")

        # Batch escape both currency signs in one transaction; single undo restores both.
        self.page.wait_for_selector('#problems-batch-actions button[data-batch-quickfix="UNESCAPED_CURRENCY"]')
        self.page.locator('#problems-batch-actions button[data-batch-quickfix="UNESCAPED_CURRENCY"]').click()
        self.page.wait_for_function("document.querySelector('#markdown').sourceEditor.value.includes('\\\\$120') && document.querySelector('#markdown').sourceEditor.value.includes('\\\\$250')")
        self.page.locator('#btn-undo').click()
        self.page.wait_for_function("document.querySelector('#markdown').sourceEditor.value.includes('经费 $120') && document.querySelector('#markdown').sourceEditor.value.includes('经费 $250')")
        self.page.locator('#btn-problems-close').click()

    def test_07_outline_scroll_spy_and_history_diff_context_jump(self):
        """Editor TOC highlights the active chapter during preview scroll and history diff rows jump to edited lines."""
        self._open_project()
        filler = '\n\n'.join(f'段落内容 {i} 用于拉长预览高度以验证目录滚动高亮。' for i in range(18))
        v1 = (
            '# 滚动与对照测试\n\n'
            '## 第一章 开头\n\n' + filler + '\n\n'
            '## 第二章 中段\n\n'
            '### 2.1 细分子节\n\n'
            '中段参考上文。\n'
            '第二章原始参数 100 nm。\n'
            '中段参考下文。\n\n' + filler + '\n\n'
            '## 第三章 结尾\n\n'
            '尾章正文内容。\n'
        )
        source(self.page, v1)
        self.page.locator('#btn-save').click()
        self.page.wait_for_function("document.querySelector('#save-indicator').textContent.includes('已保存')")

        # 1) Scroll-spy: top highlights 第一章 or title, scrolling to 2.1 highlights 2.1, collapsing 第二章 shifts active to 第二章.
        self.page.wait_for_selector('#toc a.toc-active')
        self.page.evaluate("""() => {
            const scroller = document.querySelector('#preview-pane .page-scroll');
            const target = [...document.querySelectorAll('#preview-content h3')].find(h => h.textContent.includes('细分子节'));
            scroller.scrollTop += target.getBoundingClientRect().top - scroller.getBoundingClientRect().top - 24;
            scroller.dispatchEvent(new Event('scroll'));
        }""")
        self.page.wait_for_function("document.querySelector('#toc a.toc-active')?.textContent.includes('细分子节')")
        # Collapse 第二章 without expanding it -> active highlight shifts smoothly to visible parent 第二章.
        self.page.locator('#toc .toc-row', has_text='第二章 中段').locator('> .toc-toggle').click()
        self.page.wait_for_function("document.querySelector('#toc a.toc-active')?.textContent.includes('第二章 中段')")

        # 2) Edit Chapter 2, save v2, open History & Compare -> hunk header + context + click row closes modal & jumps!
        v2 = v1.replace('第二章原始参数 100 nm。', '第二章修订参数 128 nm。')
        source(self.page, v2)
        self.page.locator('#btn-save').click()
        self.page.wait_for_function("document.querySelector('#save-indicator').textContent.includes('已保存')")

        # Move cursor to line 1 before opening history compare so click-jump is unmistakably observable.
        self.page.evaluate("document.querySelector('#markdown').sourceEditor.setSelectionRange(0, 0)")
        self.page.locator('#menu-save > summary').click()
        self.page.locator('#btn-history').click()
        self.page.wait_for_selector('.history-lines .hunk')
        self.assertIn('细分子节', self.page.locator('.history-lines .hunk').first.inner_text())
        self.assertGreaterEqual(self.page.locator('.history-lines .context').count(), 2)
        # HRS-2.10.1: both sides of the replacement must target the actual new line.
        line = v2.splitlines().index('第二章修订参数 128 nm。') + 1
        self.assertEqual(int(self.page.locator('.history-lines .removed').first.get_attribute('data-jump-line')), line)
        added_row = self.page.locator('.history-lines .added').first
        expected_line = int(added_row.get_attribute('data-jump-line'))
        self.assertEqual(expected_line, line)
        added_row.click()
        self.page.wait_for_function("document.querySelector('#modal-layer').hidden")
        self.page.wait_for_function("""line => {
            const ed = document.querySelector('#markdown').sourceEditor;
            return ed.value.slice(0, ed.selectionStart).split('\\n').length === line;
        }""", arg=expected_line)

    def test_08_toc_auto_scroll_in_editor_source_and_offline_reader(self):
        """Scrolling preview, Markdown source, or offline HTML keeps the active TOC heading scrolled into view without fighting manual sidebar scroll."""
        self._open_project()
        sections = [
            f'## 第{i:02d}节 光学标定与参数核对\n\n' + '\n\n'.join(
                f'第{i:02d}节正文段落 {j}，用于验证长报告在侧栏收起与展开宽度变化重排、预览与离线阅读滚动时的章节定位一致性与连续性。'
                for j in range(10)
            ) + f'\n\n| 序号 | 参数 |\n| --- | --- |\n| {i} | 数值 |'
            for i in range(1, 41)
        ]
        md = '# 长报告目录跟随滚动验证\n\n' + '\n\n'.join(sections) + '\n'
        source(self.page, md)
        self.page.wait_for_selector('#toc a.toc-active')

        # Sanity: #toc must actually overflow vertically at 1000px height (force shorter viewport for deterministic test).
        self.page.set_viewport_size({'width': 1366, 'height': 720})
        self.page.wait_for_function("() => { const t = document.querySelector('#toc'); return t.scrollHeight > t.clientHeight + 100; }")

        def toc_visibility():
            return self.page.evaluate("""() => {
                const toc = document.querySelector('#toc');
                const active = toc.querySelector('a.toc-active');
                const tr = toc.getBoundingClientRect();
                const ar = active ? active.getBoundingClientRect() : null;
                return {
                    text: active?.textContent || '',
                    scrollTop: toc.scrollTop,
                    visible: !!ar && ar.top >= tr.top - 1 && ar.bottom <= tr.bottom + 1,
                };
            }""")

        # 1) Preview scroll down to section 30 -> active heading updates AND #toc scrolls to show it.
        self.page.evaluate("""() => {
            const scroller = document.querySelector('#preview-pane .page-scroll');
            const target = [...document.querySelectorAll('#preview-content h2')].find(h => h.textContent.includes('第30节'));
            scroller.scrollTop += target.getBoundingClientRect().top - scroller.getBoundingClientRect().top - 24;
            scroller.dispatchEvent(new Event('scroll'));
        }""")
        self.page.wait_for_function("document.querySelector('#toc a.toc-active')?.textContent.includes('第30节')")
        down = toc_visibility()
        self.assertGreater(down['scrollTop'], 0)
        self.assertTrue(down['visible'], down)

        # 2) Manual #toc scroll while active heading stays unchanged must NOT be snapped back.
        self.page.evaluate("""() => {
            const toc = document.querySelector('#toc');
            toc.scrollTop = 0;
            const scroller = document.querySelector('#preview-pane .page-scroll');
            scroller.scrollTop += 25;
            scroller.dispatchEvent(new Event('scroll'));
        }""")
        self.page.wait_for_timeout(120)
        self.assertEqual(self.page.evaluate("document.querySelector('#toc').scrollTop"), 0)

        # 3) Preview scroll back up to section 02 -> active updates AND #toc scrolls back near top.
        self.page.evaluate("""() => {
            const scroller = document.querySelector('#preview-pane .page-scroll');
            const target = [...document.querySelectorAll('#preview-content h2')].find(h => h.textContent.includes('第02节'));
            scroller.scrollTop += target.getBoundingClientRect().top - scroller.getBoundingClientRect().top - 24;
            scroller.dispatchEvent(new Event('scroll'));
        }""")
        self.page.wait_for_function("document.querySelector('#toc a.toc-active')?.textContent.includes('第02节')")
        up = toc_visibility()
        self.assertTrue(up['visible'], up)

        # 4) Pure Markdown source view: scrolling source editor updates active heading AND scrolls #toc into view.
        self.page.locator('.view-mode[data-view=source]').click()
        self.page.wait_for_function("document.querySelector('#edit-layout').classList.contains('source')")
        self.page.evaluate("""() => {
            const ed = document.querySelector('#markdown').sourceEditor;
            const pos = ed.value.indexOf('## 第32节');
            const block = ed.view.lineBlockAt(pos);
            ed.scrollDOM.scrollTop = Math.max(0, block.top - 12);
            ed.scrollDOM.dispatchEvent(new Event('scroll'));
        }""")
        self.page.wait_for_function("document.querySelector('#toc a.toc-active')?.textContent.includes('第32节')")
        src_down = toc_visibility()
        self.assertGreater(src_down['scrollTop'], 0)
        self.assertTrue(src_down['visible'], src_down)

        # 5) Offline exported HTML reader: scrolling body past headings (including fast jump inside tall section) scrolls only the chapter and object lists.
        html = self.page.evaluate("() => ReportStudioProgrammatic.exportHTML({sourceMode:'reading'})")
        with tempfile.TemporaryDirectory(prefix='hrs2102_reader_scroll_') as tmp:
            out = Path(tmp) / 'long.html'
            out.write_text(html, encoding='utf8')
            tab = self.page.context.new_page()
            try:
                tab.set_viewport_size({'width': 1366, 'height': 720})
                tab.goto(out.resolve().as_uri(), wait_until='domcontentloaded')
                tab.wait_for_selector('.hrs-reader-links')
                tab.wait_for_function("() => { const s = document.querySelector('.hrs-reader-links'); return s.scrollHeight > s.clientHeight + 100; }")

                # HRS-READER-PANES-01: both lists can follow without scrolling either header.
                def fixed_controls():
                    return tab.evaluate("""() => ['brand','tools','outline-head','object-tabs'].map(name => {
                        const rect = document.querySelector('.hrs-reader-'+name).getBoundingClientRect();
                        return [rect.top, rect.bottom];
                    })""")
                before = fixed_controls()
                self.assertTrue(all(0 <= top < bottom <= 720 for top, bottom in before))
                # Jump directly to the middle of section 30's body (heading already scrolled above viewport).
                tab.evaluate("""() => {
                    const p = [...document.querySelectorAll('[data-hrs-reader-root] p')].find(el => el.textContent.includes('第30节正文段落 2'));
                    window.scrollTo({top: Math.max(0, window.scrollY + p.getBoundingClientRect().top - 60), behavior: 'instant'});
                    window.dispatchEvent(new Event('scroll'));
                }""")
                tab.wait_for_function("document.querySelector('.hrs-reader-links .hrs-reader-active')?.textContent.includes('第30节')")
                reader_down = tab.evaluate("""() => {
                    const sb = document.querySelector('.hrs-reader-links');
                    const act = sb.querySelector('.hrs-reader-active');
                    const sr = sb.getBoundingClientRect();
                    const ar = act ? act.getBoundingClientRect() : null;
                    return {
                        scrollTop: sb.scrollTop,
                        visible: !!ar && ar.top >= sr.top - 1 && ar.bottom <= sr.bottom + 1,
                    };
                }""")
                self.assertGreater(reader_down['scrollTop'], 0)
                self.assertTrue(reader_down['visible'], reader_down)

                tab.wait_for_function("document.querySelector('.hrs-reader-object-order').scrollTop > 0")
                self.assertEqual(before, fixed_controls())
                # Browsing earlier chapters and opening a selector must not scroll
                # the document or either directory back to the active link.
                offsets = "() => [scrollY, document.querySelector('.hrs-reader-object-order').scrollTop]"
                position = tab.evaluate(offsets)
                tab.locator('.hrs-reader-links').hover()
                tab.mouse.wheel(0, -5000)
                tab.wait_for_function("document.querySelector('.hrs-reader-links').scrollTop === 0")
                tab.locator('.hrs-reader-theme-select').click()
                tab.keyboard.press('Escape')
                self.assertEqual(tab.locator('.hrs-reader-links').evaluate('e=>e.scrollTop'), 0)
                self.assertEqual(tab.evaluate(offsets), position)
                # Scroll back to top -> active moves to H1 title and sidebar scrolls back up.
                tab.evaluate("() => { window.scrollTo({top: 0, behavior: 'instant'}); window.dispatchEvent(new Event('scroll')); }")
                tab.wait_for_function("document.querySelector('.hrs-reader-links .hrs-reader-active')?.textContent.includes('长报告目录跟随滚动验证')")
                reader_up = tab.evaluate("""() => {
                    const sb = document.querySelector('.hrs-reader-links');
                    const act = sb.querySelector('.hrs-reader-active');
                    const sr = sb.getBoundingClientRect();
                    const ar = act ? act.getBoundingClientRect() : null;
                    return { visible: !!ar && ar.top >= sr.top - 1 && ar.bottom <= sr.bottom + 1 };
                }""")
                self.assertTrue(reader_up['visible'], reader_up)

                # 6) HRS-2.10.2 R2 (P2-02): click section 06 -> search unique text in section 33 Enter -> Esc restores & shows section 33.
                tab.locator('.hrs-reader-links a', has_text='第06节').click()
                tab.wait_for_function("document.querySelector('.hrs-reader-links .hrs-reader-active')?.textContent.includes('第06节')")
                search = tab.locator('.hrs-reader-search')
                search.fill('第33节正文段落 2')
                search.press('Enter')
                tab.wait_for_function("document.querySelector('.hrs-reader-links .hrs-reader-active')?.textContent.includes('第33节')")
                search.press('Escape')
                tab.wait_for_function("() => { const sb = document.querySelector('.hrs-reader-links'); const act = sb.querySelector('.hrs-reader-active'); if (!act || !act.textContent.includes('第33节')) return false; const sr = sb.getBoundingClientRect(), ar = act.getBoundingClientRect(); return ar.top >= sr.top - 1 && ar.bottom <= sr.bottom + 1; }")

                # Filter to section 01 while reading section 33, then clear -> section 33 must stay active AND scroll back into view.
                search.fill('第01节')
                tab.wait_for_function("document.querySelector('.hrs-reader-links').scrollTop === 0")
                search.fill('')
                tab.wait_for_function("() => { const sb = document.querySelector('.hrs-reader-links'); const act = sb.querySelector('.hrs-reader-active'); if (!act || !act.textContent.includes('第33节')) return false; const sr = sb.getBoundingClientRect(), ar = act.getBoundingClientRect(); return ar.top >= sr.top - 1 && ar.bottom <= sr.bottom + 1; }")
                # R4: a document jump releases a clicked heading, but editing search text does not.
                tab.locator('.hrs-reader-links a', has_text='第06节').click()
                tab.wait_for_function("document.querySelector('.hrs-reader-active')?.textContent.includes('第06节')")
                search.press('Control+End')
                self.assertIn('第06节', tab.locator('.hrs-reader-links .hrs-reader-active').inner_text())
                # Return through the sidebar link and verify both document edges.
                tab.locator('.hrs-reader-links a', has_text='第06节').click()
                tab.wait_for_function("""() => {
                    const h = [...document.querySelectorAll('main h2')].find(h => h.textContent.includes('第06节'));
                    return h && Math.abs(h.getBoundingClientRect().top) < 100;
                }""")
                for key, label in [('End', '第40节'), ('Home', '长报告目录跟随滚动验证')]:
                    tab.keyboard.press('Control+' + key)
                    tab.wait_for_function("label => document.querySelector('.hrs-reader-active')?.textContent.includes(label)", arg=label, timeout=3500)
                    self.assertEqual(before, fixed_controls())
                    self.assertTrue(tab.evaluate("key => key==='Home' ? scrollY===0 : scrollY+innerHeight>=document.documentElement.scrollHeight-1", key))
            finally:
                tab.close()

        # 7) HRS-2.10.2 R2 (P2-01): switch to formula tab, scroll preview to section 34, switch back -> #toc shows section 34.
        self.page.locator('.view-mode[data-view=split]').click()
        self.page.wait_for_function("document.querySelector('#edit-layout').classList.contains('split')")
        self.page.locator('#nav-kinds button[data-kind=equation]').click()
        self.page.wait_for_function("document.querySelector('#toc').hidden")
        self.page.evaluate("""() => {
            const scroller = document.querySelector('#preview-pane .page-scroll');
            const target = [...document.querySelectorAll('#preview-content h2')].find(h => h.textContent.includes('第34节'));
            scroller.scrollTop += target.getBoundingClientRect().top - scroller.getBoundingClientRect().top - 24;
            scroller.dispatchEvent(new Event('scroll'));
        }""")
        self.page.wait_for_function("document.querySelector('#toc a.toc-active')?.textContent.includes('第34节')")
        self.page.locator('#nav-kinds button[data-kind=heading]').click()
        self.page.wait_for_function("() => !document.querySelector('#toc').hidden")
        self.page.wait_for_function("() => { const toc = document.querySelector('#toc'); const act = toc.querySelector('a.toc-active'); if (!act || !act.textContent.includes('第34节')) return false; const tr = toc.getBoundingClientRect(), ar = act.getBoundingClientRect(); return ar.top >= tr.top - 1 && ar.bottom <= tr.bottom + 1; }")

        # 8) HRS-2.10.2 R3 (P2-02): collapse sidebar, scroll deep to section 32, re-expand -> BOTH #toc AND preview stay on section 32 despite width reflow.
        self.page.locator('#btn-toggle-sidebar').click()
        collapsed_metrics = self.page.evaluate("""() => {
            const scroller = document.querySelector('#preview-pane .page-scroll');
            const target = [...document.querySelectorAll('#preview-content h2')].find(h => h.textContent.includes('第32节'));
            scroller.scrollTop += target.getBoundingClientRect().top - scroller.getBoundingClientRect().top - 24;
            scroller.dispatchEvent(new Event('scroll'));
            return { width: scroller.clientWidth, scrollHeight: scroller.scrollHeight, scrollTop: scroller.scrollTop };
        }""")
        self.page.wait_for_function("document.querySelector('#toc a.toc-active')?.textContent.includes('第32节')")
        self.page.locator('#btn-toggle-sidebar').click()
        self.page.wait_for_function("() => { const toc = document.querySelector('#toc'); const act = toc.querySelector('a.toc-active'); if (!act || !act.textContent.includes('第32节')) return false; const tr = toc.getBoundingClientRect(), ar = act.getBoundingClientRect(); return ar.top >= tr.top - 1 && ar.bottom <= tr.bottom + 1; }")
        expanded_metrics = self.page.evaluate("""() => {
            const scroller = document.querySelector('#preview-pane .page-scroll');
            const sr = scroller.getBoundingClientRect();
            const limit = sr.top + Math.min(96, scroller.clientHeight * 0.22);
            const headings = [...document.querySelectorAll('#preview-content h2')];
            let visibleHeading = '';
            for (const h of headings) {
                if (h.getBoundingClientRect().top <= limit) visibleHeading = h.textContent.trim();
            }
            return {
                width: scroller.clientWidth,
                scrollHeight: scroller.scrollHeight,
                scrollTop: scroller.scrollTop,
                visibleHeading,
            };
        }""")
        self.assertLess(expanded_metrics['width'], collapsed_metrics['width'] - 50, (collapsed_metrics, expanded_metrics))
        self.assertGreater(expanded_metrics['scrollHeight'], collapsed_metrics['scrollHeight'] + 1000, (collapsed_metrics, expanded_metrics))
        self.assertIn('第32节', expanded_metrics['visibleHeading'], expanded_metrics)
        # Nudge preview scroll by +4px (simulating real user wheel/scroll) -> must remain on section 32, not snap back to section 24.
        self.page.evaluate("""() => {
            const scroller = document.querySelector('#preview-pane .page-scroll');
            scroller.dispatchEvent(new WheelEvent('wheel', { deltaY: 4, bubbles: true }));
            scroller.scrollTop += 4;
            scroller.dispatchEvent(new Event('scroll'));
        }""")
        self.page.wait_for_timeout(120)
        self.assertIn('第32节', self.page.evaluate("document.querySelector('#toc a.toc-active')?.textContent || ''"))

        # 9) HRS-2.10.2 R3 (P2-01): editing prose inside active section 02 must preserve .toc-active class and visual highlight.
        self.page.evaluate("""() => {
            const scroller = document.querySelector('#preview-pane .page-scroll');
            const target = [...document.querySelectorAll('#preview-content h2')].find(h => h.textContent.includes('第02节'));
            scroller.dispatchEvent(new WheelEvent('wheel', { deltaY: -40, bubbles: true }));
            scroller.scrollTop += target.getBoundingClientRect().top - scroller.getBoundingClientRect().top - 24;
            scroller.dispatchEvent(new Event('scroll'));
        }""")
        self.page.wait_for_function("document.querySelector('#toc a.toc-active')?.textContent.includes('第02节')")
        self.page.evaluate("""() => {
            const ed = document.querySelector('#markdown').sourceEditor;
            const marker = '第02节正文段落 9';
            const lineEnd = ed.value.indexOf('\\n', ed.value.indexOf(marker));
            const pos = lineEnd > 0 ? lineEnd : ed.value.indexOf(marker) + marker.length;
            ed.view.dispatch({ changes: { from: pos, to: pos, insert: 'ABC' }, selection: { anchor: pos + 3 } });
        }""")
        self.page.wait_for_function("document.querySelector('#preview-content')?.textContent.includes('ABC')")
        active_after_edit = self.page.evaluate("""() => {
            const active = document.querySelectorAll('#toc a.toc-active');
            const el = active[0] || null;
            const style = el ? getComputedStyle(el) : null;
            return {
                count: active.length,
                text: el?.textContent || '',
                ariaCurrent: el?.getAttribute('aria-current') || '',
                fontWeight: style ? Number(style.fontWeight) || 0 : 0,
                backgroundColor: style?.backgroundColor || '',
            };
        }""")
        self.assertEqual(active_after_edit['count'], 1, active_after_edit)
        self.assertIn('第02节', active_after_edit['text'], active_after_edit)
        self.assertEqual(active_after_edit['ariaCurrent'], 'location', active_after_edit)
        self.assertGreaterEqual(active_after_edit['fontWeight'], 600, active_after_edit)
        self.assertNotIn(active_after_edit['backgroundColor'], ('', 'rgba(0, 0, 0, 0)', 'transparent'), active_after_edit)
        # Continue scrolling within section 02 -> highlight stays on section 02.
        self.page.evaluate("""() => {
            const scroller = document.querySelector('#preview-pane .page-scroll');
            scroller.dispatchEvent(new WheelEvent('wheel', { deltaY: 20, bubbles: true }));
            scroller.scrollTop += 20;
            scroller.dispatchEvent(new Event('scroll'));
        }""")
        self.page.wait_for_timeout(120)
        self.assertIn('第02节', self.page.evaluate("document.querySelector('#toc a.toc-active')?.textContent || ''"))

        # R4: the source retains keyboard focus while the mouse scrolls the other pane.
        self.page.locator('#follow-scroll').uncheck()
        self.page.locator('.cm-content').first.focus()
        preview = self.page.locator('#preview-pane .page-scroll')
        for key, label in [('End', '第40节'), ('Home', '长报告目录跟随滚动验证')]:
            preview.hover()
            before = preview.evaluate('s => s.scrollTop')
            self.page.mouse.wheel(0, 120)
            self.page.wait_for_function("top => document.querySelector('#preview-pane .page-scroll').scrollTop > top", arg=before)
            self.page.wait_for_function("document.querySelector('#toc a.toc-active')?.textContent.includes('第02节')")
            self.page.keyboard.press('Control+' + key)
            self.page.wait_for_function("label => document.querySelector('#toc a.toc-active')?.textContent.includes(label)", arg=label, timeout=3500)
            self.assertTrue(self.page.evaluate("""key => {
                const {state}=document.querySelector('#markdown').sourceEditor.view;
                return state.selection.main.head===(key==='Home'?0:state.doc.length);
            }""", key))
