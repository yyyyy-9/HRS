"""HRS-2.9 browser regressions: history compare, external reload, object nav, search & copy race."""
import base64
import json
from pathlib import Path
from unittest.mock import patch
from browser_support import ManualService, source, value

PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII='
)


class HRS29Features(ManualService):
    def _open_project(self):
        doc_id = next(
            (key for key, path in self.server.registry.mapping.items() if Path(path).resolve() == self.project.resolve()),
            'e' * 32,
        )
        self.server.registry.register(doc_id, self.project)
        self.page.evaluate('id=>ReportStudioProgrammatic.open(id)', doc_id)
        self.page.wait_for_function("document.querySelector('#save-indicator').textContent.includes('已保存')")
        return doc_id

    def test_01_history_compare_restore_undo_and_reading_mode_external_reload(self):
        self._open_project()
        v1 = '# 版本对照\n\n## 第一节\n\n初始正文。\n'
        source(self.page, v1)
        self.page.locator('#btn-save').click()
        self.page.wait_for_function("document.querySelector('#save-indicator').textContent.includes('已保存')")

        v2 = '# 版本对照\n\n## 第一节\n\n第二版正文。\n'
        source(self.page, v2)
        self.page.locator('#btn-save').click()
        self.page.wait_for_function("document.querySelector('#save-indicator').textContent.includes('已保存')")

        # Open History & Compare -> defaults to latest pre-save backup when clean.
        self.page.locator('#menu-save > summary').click()
        self.page.locator('#btn-history').click()
        self.page.wait_for_selector('#history-version')
        self.page.wait_for_function("!document.querySelector('#modal-body .modal-help').textContent.includes('正在对照')")
        self.assertIn('所选版本 − 1 行', self.page.locator('#modal-body .modal-help').inner_text())
        self.assertEqual(self.page.locator('#modal-ok').inner_text(), '恢复到编辑区')
        self.page.locator('#modal-ok').click()
        self.page.wait_for_function("document.querySelector('#markdown').sourceEditor.value.includes('初始正文')")
        # Undo restores v2 cleanly without touching disk.
        self.page.locator('#btn-undo').click()
        self.page.wait_for_function("document.querySelector('#markdown').sourceEditor.value.includes('第二版正文')")
        self.assertEqual((self.project / 'report.md').read_text('utf8'), v2)

        # Simulate external Agent write while in reading mode: reading mode must allow disk reload!
        v3 = v2 + '\n外部 Agent 写入行。\n'
        (self.project / 'report.md').write_text(v3, encoding='utf8')
        self.page.locator('.view-mode[data-view=reading]').click()
        self.page.evaluate('() => window.dispatchEvent(new Event("focus"))')
        self.page.wait_for_function("!document.querySelector('#external-change').hidden")
        self.assertIn('外部已更新', self.page.locator('#external-change').inner_text())
        self.page.locator('#external-change').click()
        self.page.wait_for_selector('#history-version')
        self.page.wait_for_function("!document.querySelector('#modal-body .modal-help').textContent.includes('正在对照')")
        self.assertFalse(self.page.locator('#modal-ok').evaluate('el => el.hidden'))
        self.assertEqual(self.page.locator('#modal-ok').inner_text(), '重新载入磁盘稿')
        # Switching to an older backup in reading mode keeps action hidden.
        self.page.locator('#history-version').select_option(index=1)
        self.page.wait_for_function("document.querySelector('#modal-ok').hidden")
        self.page.locator('#history-version').select_option('disk')
        self.page.wait_for_function("!document.querySelector('#modal-ok').hidden")
        self.page.locator('#modal-ok').click()
        self.page.wait_for_function("document.querySelector('#markdown').sourceEditor.value.includes('外部 Agent 写入行')")
        self.assertTrue(self.page.locator('#external-change').evaluate('el => el.hidden'))

        # Dirty split edit + external change -> save triggers 409 conflict & flushes draft backup.
        self.page.locator('.view-mode[data-view=split]').click()
        source(self.page, v3 + '\n本地未保存修改。\n')
        (self.project / 'report.md').write_text(v3 + '\n再次外部写入。\n', encoding='utf8')
        self.page.locator('#btn-save').click()
        self.page.wait_for_function("document.querySelector('#save-indicator').textContent.includes('正式稿冲突')")
        self.assertIn('草稿已备份', self.page.locator('#save-indicator').inner_text())
        self.page.wait_for_function("!document.querySelector('#external-change').hidden")

    def test_02_object_navigation_nested_images_filter_and_topic_scope(self):
        (self.project / 'assets').mkdir(exist_ok=True)
        (self.project / 'assets' / 'p.png').write_bytes(PNG)
        self._open_project()
        md = (
            '# 专题一\n\n'
            '## 图像与表格\n\n'
            '行内图 ![普通行内](assets/p.png) 与链接图 [![嵌套链接图](assets/p.png)](https://example.com) 。\n\n'
            '- 列表项图 ![列表内图](assets/p.png)\n\n'
            '> 引用块图 ![引用内图](assets/p.png)\n\n'
            '```report-figure\n'
            '{"schema":"report-figure-v1","id":"fig-nav","kind":"image","caption":"结构单图","src":"assets/p.png"}\n'
            '```\n\n'
            '```mermaid\nflowchart LR\n  A[激光器] --> B[物镜]\n```\n\n'
            '| 指标 | 数值 |\n| --- | --- |\n| 波长 | 193 nm |\n\n'
            '$$\n\\Phi = k \\cdot z\n$$\n\n'
            '# 专题二\n\n'
            '$$\nE = mc^2\n$$\n'
        )
        source(self.page, md)
        self.page.locator('#render-profile').select_option('free')
        self.page.wait_for_function("document.body.dataset.renderProfile==='free'")

        self.page.locator('#nav-kinds button[data-kind=figure]').click()
        self.page.wait_for_selector('#object-list button')
        fig_items = self.page.evaluate('[...document.querySelectorAll("#object-list button b")].map(n=>n.textContent)')
        joined = '\n'.join(fig_items)
        for expected in ('普通行内', '嵌套链接图', '列表内图', '引用内图', '结构单图', '激光器'):
            self.assertIn(expected, joined)

        # Filtering narrows list and restores cleanly.
        self.page.locator('#nav-filter').fill('嵌套链接图')
        self.assertEqual(self.page.locator('#object-list button').count(), 1)
        self.page.locator('#nav-filter').fill('')

        self.page.locator('#nav-kinds button[data-kind=table]').click()
        self.assertIn('指标', self.page.locator('#object-list').inner_text())

        self.page.locator('#nav-kinds button[data-kind=equation]').click()
        self.assertEqual(self.page.locator('#object-list button').count(), 2)
        # Focusing 专题二 restricts equation list to 1 item.
        self.page.locator('#topic-select').select_option(index=2)
        self.page.wait_for_function("document.querySelectorAll('#object-list button').length===1")
        self.assertIn('mc^2', self.page.locator('#object-list').inner_text())

    def test_03_rendered_search_does_not_cross_math_and_copy_button_tracks_latest_selection(self):
        self._open_project()
        md = '# 查找与复制\n\n第一段：前文$x+y$后文。\n\n第二段：完全独立的新选区内容。\n'
        source(self.page, md)
        self.page.wait_for_selector('#preview-content .markdown-math')

        # Rendered search must not concatenate text across inline math.
        self.page.keyboard.press('Control+f')
        self.page.wait_for_selector('#document-search:not([hidden])')
        self.page.locator('#search-scope').select_option('preview')
        self.page.locator('#search-query').fill('前文后文')
        self.page.wait_for_function("document.querySelector('#search-count').textContent==='0 / 0'")
        self.page.locator('#search-query').fill('前文')
        self.page.wait_for_function("document.querySelector('#search-count').textContent==='1 / 1'")
        self.page.keyboard.press('Escape')

        # Fast selection change clears stale preview-copy snapshot before rAF completes.
        result = self.page.evaluate('''() => {
            const ps = [...document.querySelectorAll('#preview-content p')];
            const r1 = document.createRange(); r1.selectNodeContents(ps[0]);
            const sel = getSelection(); sel.removeAllRanges(); sel.addRange(r1);
            document.dispatchEvent(new Event('selectionchange'));
            const btn = document.querySelector('#btn-preview-copy-markdown');
            return { hiddenImmediatelyAfterChange: btn.hidden };
        }''')
        self.assertTrue(result['hiddenImmediatelyAfterChange'])
        self.page.wait_for_function("!document.querySelector('#btn-preview-copy-markdown').hidden")
