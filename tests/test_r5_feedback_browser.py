"""R5 feedback: actual shared editor, exact source and bounded display changes."""
import json
from browser_support import ManualService
from browser_support import source, value

TABLE={'schema':'report-table-v1','id':'tbl-r5','caption':'表题 $E=mc^2$',
       'rows':[[{'text':'参数','rowspan':1,'colspan':1}], [{'text':'内容','rowspan':1,'colspan':1}]]}
FIGURE={'schema':'report-figure-v1','id':'fig-r5','caption':'原图题', 'kind':'mermaid','source':'flowchart LR\n A[开始] --> B[结束]'}
def fence(lang,obj):return '```'+lang+'\n'+json.dumps(obj,ensure_ascii=False,indent=2)+'\n```\n'

class R5Editor(ManualService):
    def select_text(self,needle,start=0,end=None):
        self.page.wait_for_function("needle=>[...document.querySelectorAll('#preview-content [data-block-editor]')].some(n=>n.textContent.includes(needle))",arg=needle)
        self.page.evaluate('''({needle,start,end})=>{
          const target=[...document.querySelectorAll('#preview-content [data-block-editor]')].find(n=>n.textContent.includes(needle));
          target.focus({preventScroll:true});
          const walker=document.createTreeWalker(target,NodeFilter.SHOW_TEXT);const nodes=[];let n;while(n=walker.nextNode())nodes.push(n);
          const text=nodes.map(n=>n.nodeValue).join(''),at=text.indexOf(needle);let offset=0,a,b;
          for(const node of nodes){if(!a&&offset+node.length>=at+start)a=[node,at+start-offset];if(!b&&offset+node.length>=at+end)b=[node,at+end-offset];offset+=node.length;}
          const r=document.createRange();r.setStart(...a);r.setEnd(...b);const s=getSelection();s.removeAllRanges();s.addRange(r);
        }''',{'needle':needle,'start':start,'end':len(needle.encode('utf-16-le'))//2 if end is None else end})

    def test_01_quote_wrap_split_and_chinese_italic(self):
        raw='# 显示\n\n>s\n>x\n\n*中文斜体* *abcd*\n\n'+'长段文字😀'*90+'\n'
        source(self.page,raw)
        self.assertEqual(self.page.locator('#preview-content blockquote p').evaluate('n=>getComputedStyle(n).whiteSpace'),'pre-line')
        self.assertIn('style',self.page.locator('#preview-content em').first.evaluate('n=>getComputedStyle(n).fontSynthesis'))
        self.page.wait_for_function("document.querySelector('#markdown').sourceEditor.view.lineWrapping")
        self.assertLess(self.page.locator('.cm-scroller').evaluate('n=>n.scrollWidth-n.clientWidth'),6)
        self.page.locator('#source-wrap').uncheck();self.page.wait_for_function("!document.querySelector('#markdown').sourceEditor.view.lineWrapping")
        self.assertGreater(self.page.locator('.cm-scroller').evaluate('n=>n.scrollWidth-n.clientWidth'),1000)
        self.page.locator('#source-wrap').check();self.page.wait_for_function("document.querySelector('#markdown').sourceEditor.view.lineWrapping")
        divider=self.page.locator('#split-divider');divider.focus()
        for _ in range(18):self.page.keyboard.press('ArrowLeft')
        self.assertEqual(divider.get_attribute('aria-valuenow'),'30')
        for _ in range(25):self.page.keyboard.press('ArrowRight')
        self.assertEqual(divider.get_attribute('aria-valuenow'),'70')
        self.page.set_viewport_size({'width':700,'height':900});self.assertFalse(divider.is_visible())
        self.assertEqual(value(self.page),raw)

    def test_02_preview_selection_formats_and_inserts_at_real_position(self):
        raw='# 编辑😀\r\n\r\n## 章节\r\n\r\n前文 **加粗文字** 和 *斜体文字*，结尾。\r\n'
        source(self.page,raw)
        self.page.evaluate("document.querySelector('#markdown').sourceEditor.setSelectionRange(0)")
        self.select_text('结尾')
        self.page.locator('[data-insert=bold]').click()
        self.page.wait_for_function("document.querySelector('#markdown').sourceEditor.value.includes('**结尾**')")
        self.select_text('前文')
        self.page.locator('[data-insert=italic]').click()
        self.page.wait_for_function("document.querySelector('#markdown').sourceEditor.value.includes('*前文*')")
        self.select_text('加粗文字',2,2)
        self.page.locator('[data-insert=inline-math]').click()
        self.page.wait_for_function("document.querySelector('#markdown').sourceEditor.value.includes('加粗$E=mc^2$文字')")
        self.assertTrue(value(self.page).startswith('# 编辑😀\r\n'))
        self.assertIn('和 *斜体文字*',value(self.page))

    def test_03_folded_table_edit_and_preview_object_delete_undo(self):
        raw='# 对象\n\n## 章节\n\n'+fence('report-table',TABLE)
        source(self.page,raw)
        self.page.locator('.source-fold-summary button').filter(has_text='编辑').click()
        self.page.locator('#modal-ok').wait_for(state='visible')
        self.page.locator('#modal-cancel').click()
        self.page.locator('#preview-content .hrs-table-tools').click(position={'x':8,'y':8})
        self.page.wait_for_function("document.querySelector('.preview-object-selected')!==null")
        self.page.keyboard.press('Delete')
        self.page.wait_for_function("!document.querySelector('#markdown').sourceEditor.value.includes('tbl-r5')")
        self.page.locator('#btn-undo').click()
        self.page.wait_for_function("document.querySelector('#preview-content table')!==null")
        self.assertEqual(value(self.page),raw)

    def test_04_list_inline_edit_keeps_markers_nested_task_and_other_bytes(self):
        raw='# 清单\r\n\r\n## 章节\r\n\r\n- 第一项\r\n  - 子项目\r\n- [ ] 待办事项\r\n\r\n保留 **正文**。\r\n'
        source(self.page,raw)
        target=self.page.locator('#preview-content [data-block-editor]').filter(has_text='第一项')
        target.dblclick();self.assertEqual(target.get_attribute('contenteditable'),'true')
        self.page.keyboard.press('Control+a');self.page.keyboard.insert_text('改过的第一项')
        self.page.locator('#source-wrap').click()
        self.page.wait_for_function("document.querySelector('#markdown').sourceEditor.value.includes('- 改过的第一项\\r\\n')")
        self.assertIn('  - 子项目\r\n- [ ] 待办事项',value(self.page))
        self.assertTrue(value(self.page).endswith('保留 **正文**。\r\n'))
        nested=self.page.locator('#preview-content [data-block-editor]').filter(has_text='子项目')
        nested.dblclick();self.page.keyboard.press('End');self.page.keyboard.press('Enter')
        try:self.page.wait_for_function("document.activeElement?.classList.contains('preview-text-editor')&&document.activeElement.isContentEditable")
        except Exception:
            print('LIST_ENTER_DEBUG',value(self.page),self.page.locator('#preview-content .doc-block[data-type=list]').inner_html(),self.page.evaluate('document.activeElement.outerHTML'),flush=True);raise
        self.page.keyboard.insert_text('新增细节')
        self.page.locator('#preview-content input.hrs-task-checkbox').check()
        self.page.wait_for_function("document.querySelector('#markdown').sourceEditor.value.includes('  - 子项目\\r\\n  - 新增细节\\r\\n- [x] 待办事项')")

    def test_05_caption_inline_math_and_undo(self):
        raw='# 题注\n\n## 章节\n\n'+fence('report-figure',FIGURE)+'\n'+fence('report-table',TABLE)
        source(self.page,raw)
        self.page.wait_for_function("document.querySelector('#preview-content caption .markdown-math > svg')!==null")
        self.page.locator('#preview-content figcaption').dblclick()
        field=self.page.get_by_role('textbox',name='编辑题注');field.fill('新图题 $x^2$');field.press('Enter')
        self.page.wait_for_function("document.querySelector('#preview-content figcaption .markdown-math > svg')!==null")
        self.assertIn('新图题 $x^2$',value(self.page))
        self.page.locator('#btn-undo').click();self.page.wait_for_function("document.querySelector('#preview-content figcaption').textContent.includes('原图题')")
        self.assertEqual(value(self.page),raw)
        self.page.locator('[data-view=reading]').click();self.page.locator('#preview-content figcaption').click()
        self.assertFalse(self.page.locator('.preview-object-selected').count())

    def test_06_typing_and_same_source_render_keep_preview_anchor(self):
        key='a'*32;self.server.registry.register(key,self.project)
        self.page.evaluate('id=>ReportStudioProgrammatic.open(id)',key)
        text='# 长稿\n\n## 章节\n\n'+('\n\n'.join('段落%d：保持滚动位置。'%i for i in range(100)))+'\n\n'+fence('report-figure',FIGURE)
        source(self.page,text)
        self.page.locator('#follow-scroll').check()
        # HRS-2.9: wait for the long document, then exercise an actual preview
        # gesture. Programmatic scrollTop on the previous, empty preview can
        # pass at zero and doesn't express an intent to suspend input follow.
        self.page.wait_for_selector('#preview-content .report-figure-wrap')
        self.page.locator('.page-scroll').first.hover()
        self.page.mouse.wheel(0,1800)
        self.page.wait_for_function("document.querySelector('.page-scroll').scrollTop>1500")
        self.page.evaluate("()=>{const e=document.querySelector('#markdown').sourceEditor;e.setSelectionRange(e.value.indexOf('段落0'));e.focus();}")
        scroller=self.page.locator('.page-scroll').first
        self.assertGreater(scroller.evaluate('n=>n.scrollTop'),1500)
        # Saving may add timestamp rows above the viewport. The same text
        # must stay at the same visible height even when scrollTop compensates.
        def visible_anchor():
            return scroller.evaluate("""pane=>{
                const bounds=pane.getBoundingClientRect();
                const p=[...pane.querySelectorAll('.doc-block p')].find(node=>{
                    const r=node.getBoundingClientRect();
                    return r.height>0&&r.top>=bounds.top+8&&r.bottom<bounds.bottom;
                });
                return [p.textContent,p.getBoundingClientRect().top-bounds.top];
            }""")
        label,before=visible_anchor()
        self.assertIn('保持滚动位置',label)
        self.page.keyboard.insert_text('新输入😀')
        self.page.locator('#preview-content p').filter(has_text='新输入😀段落0').wait_for()
        current,after=visible_anchor()
        self.assertEqual(current,label)
        self.assertLess(abs(after-before),3)
        self.page.locator('#btn-save').click()
        self.page.wait_for_function("document.querySelector('#save-indicator').textContent.includes('已保存')&&!document.querySelector('#markdown').sourceEditor.readOnly")
        current,saved=visible_anchor()
        self.assertEqual(current,label)
        self.assertLess(abs(saved-after),3)
        if self.evidence:self.page.screenshot(path=str(self.evidence/'editor-layout.png'))

    def test_07_pipe_caption_formula_note_and_late_dom_range_guard(self):
        raw='# 题注\n\n## 内容\n\n| 参数 | 说明 |\n| --- | --- |\n| A | 文本 |\n\n[^a]: 说明来源。\n'
        source(self.page,raw)
        self.page.locator('#preview-content .hrs-table-kind').dblclick()
        field=self.page.get_by_role('textbox',name='编辑题注');field.fill('很长的表题'*25)
        self.assertLessEqual(field.bounding_box()['width'],self.page.locator('#preview-content .report-table-wrap').bounding_box()['width'])
        field.fill('新表题 $x^2$[^a]');field.press('Enter')
        self.page.wait_for_function("document.querySelector('#preview-content caption .markdown-math > svg')!==null")
        self.assertIn(': 新表题 $x^2$[^a] {#tbl-',value(self.page))
        self.assertEqual(self.page.locator('#preview-content .hrs-footnotes li').count(),1)
        guard=self.page.evaluate(r'''()=>{
          const old='前文😀\r\n同名内容\r\n尾部';const start=old.indexOf('同名');
          const shifted=SourceMap.rebaseUnchanged('增加'+old,old,{start,end:start+4},'同名内容');
          let denied=false;try{SourceMap.rebaseUnchanged(old.replace('同名内容','已改内容'),old,{start,end:start+4},'同名内容')}catch{denied=true}
          return {shifted,denied,start};
        }''')
        self.assertEqual(guard['shifted']['start'],guard['start']+2);self.assertTrue(guard['denied'])

    def test_08_image_zoom_group_caption_and_export_have_no_editor_selection(self):
        from PIL import Image
        for name,color in [('a.png','blue'),('b.png','green')]:Image.new('RGB',(60,30),color).save(self.project/'assets'/name)
        image={'schema':'report-figure-v1','id':'fig-photo','caption':'单图题','kind':'image','src':'assets/a.png','alt':'单图'}
        raw='# 图形\n\n## 内容\n\n'+fence('report-figure',image)+'\n::: {#fig-group layout-ncol=2}\n\n![子图 $x^2$](assets/a.png)\n\n![第二张](assets/b.png)\n\n组图题\n\n:::\n'
        source(self.page,raw)
        self.page.wait_for_function("document.querySelector('#preview-content .image-group-subcaption .markdown-math > svg')!==null")
        self.page.locator('#preview-content .report-figure-wrap:not(.report-image-group) img').click()
        self.page.get_by_role('dialog',name='查看图片').wait_for(state='visible');self.page.get_by_role('button',name='关闭',exact=True).click()
        self.page.locator('#preview-content .report-image-group figcaption').dblclick()
        field=self.page.get_by_role('textbox',name='编辑题注');field.fill('组图新题 $E=mc^2$');field.press('Enter')
        self.page.wait_for_function("document.querySelector('#preview-content .report-image-group figcaption .markdown-math > svg')!==null")
        self.assertIn('::: {#fig-group layout-ncol=2}',value(self.page));self.assertNotIn('```report-image-group',value(self.page))
        self.page.locator('#preview-content .report-image-group figcaption').click(position={'x':4,'y':4})
        self.assertEqual(self.page.locator('.preview-object-selected').count(),1)
        html=self.page.evaluate("()=>ReportStudioProgrammatic.exportHTML({sourceMode:'recompilable'})")
        offline=self.browser.new_page();offline.set_content(html)
        self.assertEqual(offline.locator('.preview-object-selected,[data-block-editor],[contenteditable]').count(),0)
        self.assertEqual(offline.locator('.image-group-subcaption .markdown-math > svg').count(),1);offline.close()

    def test_09_split_flow_and_original_syntax(self):
        """PREVIEW-EDIT-01. Keep literal markers and continue the last item, including EOF."""
        p=self.page
        prefix='# 文稿\n\n> 摘要：初值\n\n__条件__ [说明][k] $x_1$ [^n]。\n\n[k]: https://example.com "资料"\n\n[^n]: 注释\n\n'
        raw=prefix+'- 甲\n- 乙\n\n末段'
        source(p,raw)
        def focus(text):
            p.locator('#preview-content [data-block-editor]').filter(has_text=text).first.dblclick()
            p.keyboard.press('End')
        def active(text):
            p.wait_for_function("t=>document.activeElement.isContentEditable&&document.activeElement.textContent===t",arg=text)
        focus('摘要');p.keyboard.insert_text('一')
        focus('条件');p.keyboard.insert_text('补充')
        self.assertEqual(value(p),raw.replace('初值','初值一').replace('。','。补充'))
        focus('乙');p.keyboard.press('Enter');p.keyboard.insert_text('丙')
        p.keyboard.press('Tab')
        p.wait_for_function("()=>document.querySelector('#preview-content li li [data-block-editor]')===document.activeElement")
        self.assertIn('\n  - 丙\n\n末段',value(p))
        p.keyboard.press('Shift+Tab');active('丙')
        p.keyboard.press('Enter');p.keyboard.press('Enter');p.keyboard.insert_text('附注')
        self.assertTrue(value(p).endswith('- 乙\n- 丙\n\n附注\n\n末段'))
        p.keyboard.press('Shift+Enter');p.keyboard.insert_text('续行')
        self.assertIn('附注  \n续行\n\n末段',value(p))
        p.keyboard.press('ArrowDown');active('末段')
        p.keyboard.press('End');p.keyboard.press('Enter');p.keyboard.insert_text('尾声')
        p.keyboard.press('Enter');p.keyboard.insert_text('继续')
        self.assertTrue(value(p).endswith('末段\n\n尾声\n\n继续'))
        p.keyboard.press('Home');p.keyboard.press('Backspace');active('尾声继续')
        p.keyboard.press('Home');p.keyboard.press('Backspace');active('末段尾声继续')
        self.assertTrue(value(p).endswith('末段尾声继续'))
        p.keyboard.press('Escape')
        source(p,'# 记录\n\n- 第一项\n- 文末项')
        focus('文末项');p.keyboard.press('Enter');p.keyboard.insert_text('新增')
        self.assertEqual(value(p),'# 记录\n\n- 第一项\n- 文末项\n- 新增')

    def test_10_split_cells_and_math_target_one_source_range(self):
        """PREVIEW-EDIT-01. Tab, cancel, MathLive, tag and a merged cell preserve the rest of the source."""
        p=self.page
        raw='# 记录\n\n| 参数 | 量值 | 判据 |\n|---|---:|---|\n| A | 0.25 mm | $|k_z|<n$ |\n| B | 0.35 mm | $x^2$ |\n\n: 结果 {#tbl-obj}\n\n'
        raw+='<!-- hrs:eq id=eq-test -->\n\\[\nx_i^2\\tag{3}\n\\]\n'
        source(p,raw)
        p.locator('#preview-content td[data-cell-col="1"]').first.dblclick()
        field=p.get_by_role('textbox',name='编辑单元格')
        field.fill('0.30 mm');field.press('Tab')
        self.assertEqual(field.input_value(),'$|k_z|<n$')
        field.press('Shift+Tab');field.press('Enter');self.assertEqual(field.input_value(),'0.35 mm')
        field.fill('取消');field.press('Escape')
        expected=raw.replace('0.25','0.30')
        self.assertEqual(value(p),expected)
        def edit(selector):
            p.locator('#preview-content '+selector).first.dblclick()
            math=p.locator('#preview-content math-field[data-ready="1"]')
            math.wait_for()
            math.evaluate("m=>{m.executeCommand('moveToMathfieldEnd');m.insert('+z')}")
            return math
        math=edit('td .markdown-math')
        p.keyboard.press('Escape');self.assertEqual(value(p),expected)
        math=edit('.math-display')
        p.keyboard.press('Enter');self.assertIn('+z',value(p))
        self.assertIn('id=eq-test',value(p));self.assertIn(r'\tag{3}',value(p))
        p.locator('#btn-undo').click()
        self.assertEqual(value(p),expected)
        table={**TABLE,'rows':[[{'text':'合并','rowspan':1,'colspan':2},None],
                              [{'text':x,'rowspan':1,'colspan':1} for x in ('左','右')]]}
        grid='# 读数\n\n'+fence('report-table',table)
        source(p,grid);p.locator('#preview-content th[colspan="2"]').dblclick()
        field.fill('新表头');field.press('Enter')
        self.assertEqual(field.input_value(),'左');field.press('Escape')
        self.assertEqual(value(p),grid.replace('合并','新表头'))

    def test_11_r2_preview_edge_fixes_and_interaction_rules(self):
        """HRS-2.11-R2: pipe whitespace, TOC commit sync, invalid search guard, group caption/width, explicit controls."""
        from PIL import Image
        for name,color in [('r2a.png','blue'),('r2b.png','green')]:Image.new('RGB',(60,30),color).save(self.project/'assets'/name)
        p=self.page
        raw=(
            '# 回归\n\n'
            '第一段内容。\n\n第二段内容。\n\n'
            '| 参数 | 数值 | 公式 |\n| --- | --- | --- |\n| 狭缝 | 0.25 mm | $x=1$ |\n: 参数表 {#tbl-r2}\n\n'
            '::: {layout-width=75 #fig-r2 layout-ncol=2}\n\n'
            '![子图A](assets/r2a.png)\n\n![子图B](assets/r2b.png)\n\n:::\n\n'
            '```mermaid\nflowchart LR\n  A[起] --> B[止]\n```\n\n'
            '参见 @tbl:tbl-r2 与 @fig:fig-r2。\n\n'
            '## 末章标题\n\n短尾。\n'
        )
        source(p,raw)
        # P2-3: double-click paragraph -> single-click adjacent editable paragraph switches directly.
        p.locator('#preview-content p[data-block-editor]').filter(has_text='第一段内容').dblclick()
        p.wait_for_function("()=>document.activeElement?.textContent?.includes('第一段内容')")
        p.locator('#preview-content p[data-block-editor]').filter(has_text='第二段内容').click()
        p.wait_for_function("()=>document.activeElement?.isContentEditable&&document.activeElement?.textContent?.includes('第二段内容')")
        p.keyboard.press('End');p.keyboard.insert_text('续')
        self.assertIn('第二段内容。续',value(p))
        p.keyboard.press('Escape')
        # P1-1 & P2-3: pipe cell trailing space trims cleanly, caret placed at end (no select-all), Tab back works.
        p.locator('#preview-content td[data-cell-col="1"]').first.dblclick()
        field=p.get_by_role('textbox',name='编辑单元格')
        self.assertEqual(field.evaluate("el=>[el.selectionStart,el.selectionEnd]"),[7,7])
        field.fill('0.30 mm ');field.press('Tab')
        self.assertEqual(field.input_value(),'$x=1$')
        field.press('Shift+Tab');self.assertEqual(field.input_value(),'0.30 mm')
        # P1-3: invalid pipe cell multiline must block Ctrl+H from opening search & freezing preview.
        field.fill('一\n二')
        field.press('Control+h')
        p.wait_for_timeout(80)
        self.assertTrue(p.locator('#document-search').is_hidden())
        self.assertEqual(p.locator('.hrs-inline-cell.invalid').count(),1)
        field.press('Escape')
        self.assertIn('| 狭缝 | 0.30 mm | $x=1$ |',value(p))
        # P1-2: shorten cell text and immediately click last #toc heading without stale range error.
        p.locator('#preview-content td[data-cell-col="1"]').first.dblclick()
        field.fill('短')
        p.locator('#toc a',has_text='末章标题').click()
        p.wait_for_function("()=>{const e=document.querySelector('#markdown').sourceEditor;return e.value.slice(e.selectionStart).startsWith('## 末章标题')}")
        # P1-4 & P1-5 & P2-4: uncaptioned group inline add caption with trailing space; layout-width first attr + blur cancel.
        p.locator('#preview-content .report-image-group figcaption').dblclick()
        cap=p.get_by_role('textbox',name='编辑题注')
        cap.fill('新增组图题 ');cap.press('Enter')
        p.wait_for_function("()=>document.querySelector('#markdown').sourceEditor.value.includes('\\n新增组图题\\n')")
        p.locator('#preview-content .report-image-group [data-edit-width]').click()
        p.locator('.hrs-inline-width button',has_text='50%').click()
        p.locator('#preview-content h1').click()
        self.assertIn('layout-width=75',value(p))
        p.locator('#preview-content .report-image-group [data-edit-width]').click()
        p.locator('.hrs-inline-width button',has_text='50%').click()
        p.locator('.hrs-inline-width button',has_text='应用').click()
        p.wait_for_function("()=>document.querySelector('#markdown').sourceEditor.value.includes('::: {layout-width=50 #fig-r2 layout-ncol=2}')")
        # P2-2: explicit table edit button (free menu + engineering bar), Shift+dblclick table math -> formula modal, Mermaid dblclick -> diagram modal.
        if p.locator('#preview-content .report-table-wrap .hrs-table-menu summary').count():
            p.locator('#preview-content .report-table-wrap .hrs-table-menu summary').click()
        p.locator('#preview-content .report-table-wrap [data-table-edit]').click()
        p.wait_for_selector('#modal-layer:not([hidden])');self.assertIn('表格',p.locator('#modal-title').inner_text())
        p.locator('#modal-cancel').click()
        p.locator('#preview-content td .markdown-math').dblclick(modifiers=['Shift'])
        p.wait_for_selector('#modal-layer:not([hidden])');self.assertIn('公式',p.locator('#modal-title').inner_text())
        p.locator('#modal-cancel').click()
        p.locator('#preview-content .mermaid-card').dblclick()
        p.wait_for_selector('#modal-body .modal-diagram-svg svg');self.assertIn('图形',p.locator('#modal-title').inner_text())
        p.locator('#modal-cancel').click()
        # P2-1: 0ms image zoom and hover reference popover edit target.
        p.locator('#preview-content .report-image-group img').first.click()
        p.get_by_role('dialog',name='查看图片').wait_for(state='visible')
        p.get_by_role('button',name='关闭',exact=True).click()
        p.locator('#preview-content [data-xref-raw]').first.hover()
        p.locator('.hrs-ref-popover-edit').wait_for(state='visible')
        p.locator('.hrs-ref-popover-edit').click()
        sel=p.locator('.hrs-inline-reference select');sel.wait_for(state='visible')
        sel.select_option('@fig:fig-r2')
        p.wait_for_function("()=>document.querySelector('#markdown').sourceEditor.value.includes('参见 @fig:fig-r2 与 @fig:fig-r2。')")
        # HRS-2.11-R3: reading keeps the preview card without an edit action.
        p.locator('[data-view=reading]').click()
        p.locator('#preview-content [data-xref-raw]').first.hover()
        p.locator('.hrs-ref-popover-head').wait_for(state='visible')
        self.assertEqual(p.locator('.hrs-ref-popover-edit').count(),0)

    def test_12_r3_duplicate_targets(self):
        """HRS-2.11-R3: the clicked occurrence owns the edit, including after caption blur."""
        from PIL import Image
        p=self.page
        Image.new('RGB',(64,32),'blue').save(self.project/'assets'/'pixel.png')
        table='| 参数 | 数值 |\n| --- | --- |\n| 狭缝 | 0.25 mm |\n\n: 结果 {#tbl-same}\n\n'
        group='::: {#fig-same layout-ncol=2}\n\n![甲](assets/pixel.png)\n\n![乙](assets/pixel.png)\n\n组图\n\n:::\n\n'
        raw='# 复核\n\n'+table+group+'## 第二组\n\n'+table.replace('0.25','0.40')+group
        source(p,raw)
        tables=p.locator('#preview-content .report-table-wrap')
        tables.nth(1).wait_for()
        tables.nth(1).locator('.hrs-table-menu summary').click()
        tables.nth(1).locator('[data-table-edit]').click()
        field=p.get_by_role('textbox',name='第 2 行第 2 列',exact=True)
        self.assertEqual(field.input_value(),'0.40 mm')
        field.fill('0.55 mm');field.press('Tab');p.locator('#modal-ok').click()
        updated=raw.replace('0.40','0.55')
        self.assertEqual(value(p),updated)
        groups=p.locator('#preview-content .report-image-group')
        groups.nth(1).locator('figcaption').dblclick()
        p.get_by_role('textbox',name='编辑题注').fill('修改后的组图')
        groups.nth(1).locator('[data-edit-width]').click()
        groups.nth(1).get_by_role('button',name='50%').click()
        groups.nth(1).get_by_role('button',name='应用',exact=True).click()
        self.assertTrue(value(p).startswith(updated[:-len(group)]))
        self.assertIn('修改后的组图',value(p))
        self.assertIn('layout-width=50',value(p))
        p.locator('#render-profile').select_option('engineering')
        tables.nth(0).locator('.hrs-table-heading-caption').wait_for()
        self.assertEqual(tables.nth(1).locator('.hrs-table-heading-caption').inner_text(),'结果')
        self.assertEqual(groups.nth(1).locator('figcaption').inner_text(),'修改后的组图')
        # Blur and click in one turn, before the scheduled preview refresh.
        source(p,'# 首次补题\n\n'+table.split('\n\n')[0]+'\n\n后文')
        tables.first.locator('.hrs-table-heading-caption').filter(has_text='表 1').wait_for()
        p.wait_for_function("document.querySelectorAll('#preview-content .report-table-wrap').length===1")
        tables.first.locator('.hrs-table-heading-caption').dblclick()
        p.get_by_role('textbox',name='编辑题注').fill('新表题')
        tables.first.locator('[data-table-edit]').evaluate('button=>{document.activeElement.blur();button.click()}')
        self.assertEqual(field.input_value(),'0.25 mm')
        self.assertIn(': 新表题 {#tbl-',value(p))
        self.assertTrue(value(p).endswith('\n\n后文'))

    def test_13_r3_pending_outline(self):
        """HRS-2.11-R3: rebase the second identical heading before the debounced render."""
        p=self.page
        raw='# 文稿\n\n## 同名\n\n甲\n\n## 同名\n\n乙\n\n## 尾章\n'
        source(p,raw)
        p.locator('#toc a',has_text='尾章').wait_for()
        extra='## 同名\n\n前插\n\n'
        for remove in (False,True):
            p.evaluate("""({extra,remove})=>{
              const view=document.querySelector('#markdown').sourceEditor.view;
              const old=[...document.querySelectorAll('#toc a')].filter(a=>a.textContent.includes('同名')).at(-1);
              const from=view.state.doc.toString().indexOf('## ');
              view.dispatch({changes:{from,to:from+(remove?extra.length:0),insert:remove?'':extra}});
              old.click();
            }""",dict(extra=extra,remove=remove))
            p.wait_for_function("""()=>{const e=document.querySelector('#markdown').sourceEditor;
              return e.selectionStart===e.value.lastIndexOf('## 同名') &&
                document.querySelector('#toc .toc-active')?.closest('li')?.dataset.headingStart===String(e.selectionStart)}""")

    def test_14_insert_block_at_preview_blank(self):
        """HRS-PREVIEW-IMAGE-01. Use the uncommitted paragraph, including after a dialog."""
        from test_v061_import_contract import PNG
        p=self.page
        def image(name):
            return dict(name=name+'.png',mimeType='image/png',buffer=PNG)
        # Substitute only the native clipboard response. A stale left caret
        # here would split the visible heading from its hidden source ID.
        (self.project/'assets/probe.png').write_bytes(PNG)
        p.route('**/api/clipboard/paste',lambda route:route.fulfill(json={'ok':True,'path':'assets/probe.png'}))
        cases=[('image','"kind": "image"'),('image-group','::: {#fig-'),
               ('table','```report-table'),('math','<!-- hrs:eq id='),
               ('figure','"kind": "mermaid"'),('code','```python'),
               ('paste-graphic','assets/probe.png'),('list','- 第一项'),('snippet','快速记录。')]
        cases.extend(('h'+str(n),'#'*n+' '+s+'级标题') for n,s in enumerate('一二三四五六',1))
        cases.extend(('list-'+s,'<!-- hrs:list style='+s+' -->') for s in ('decimal','lower-alpha','paren-decimal','paren-lower-alpha'))
        for kind,marker in cases:
            nl='\r\n' if kind in ('math','list-decimal','h3') else '\n'
            heading=kind.startswith(('h','list-','paste-','snippet'))
            lead='# 文稿'+nl*2+('## ' if heading else '')+'插入点 '+kind+(' {#sec-one}' if heading else '')
            prefix=lead+nl*2
            suffix=nl*2+'后文' if kind!='code' else ''
            raw=lead+suffix
            source(p,raw)
            tag='h2' if heading else 'p'
            p.locator('#preview-content '+tag+'[data-block-editor]').filter(has_text='插入点 '+kind).first.dblclick()
            p.keyboard.press('End');p.keyboard.press('Enter')
            self.assertEqual(value(p),raw)
            button=p.locator('[data-insert="'+kind+'"]')
            if kind.startswith('list-'):
                p.locator('#list-picker summary').click()
                button=p.locator('[data-list-style="'+kind[5:]+'"]')
            elif kind.startswith('h'):p.locator('#heading-picker summary').click()
            elif kind=='image-group':p.locator('#image-picker summary').click()
            elif not button.is_visible():p.locator('#tool-overflow summary').click()
            if kind=='image':
                with p.expect_file_chooser() as picker:button.click()
                picker.value.set_files(image('sample'))
            else:button.click()
            if kind=='image-group':
                p.locator('#modal-body input[type=file]').set_input_files([image('a'),image('b')])
                p.locator('.group-editor-row').nth(1).wait_for()
            if kind=='snippet':p.get_by_label('片段 Markdown',exact=True).fill('快速记录{{cursor}}。')
            if kind in ('image-group','table','figure','snippet'):p.locator('#modal-ok').click()
            p.wait_for_function("s=>document.querySelector('#markdown').sourceEditor.value.includes(s)",arg=marker)
            result=value(p)
            self.assertTrue(result.startswith(prefix) and result.endswith(suffix),result)
            body=result[len(prefix):len(result)-len(suffix)]
            self.assertEqual(body,body.strip())
            if kind.startswith('list-'):self.assertEqual(body,marker+nl+'1. 第一项'+nl+'1. 第二项')
            if kind.startswith('h'):self.assertEqual(body,marker)
            if nl=='\r\n':self.assertNotIn('\n',body.replace(nl,''))
            p.locator('#btn-undo').click()
            self.assertEqual(value(p),raw)

    def test_15_inline_object_edit_backspace_and_cut_keep_object(self):
        """HRS-PREVIEW-BACKSPACE-DELETE-01: Backspace/Delete/Ctrl+X in inline object editors must edit text, not delete the whole object."""
        from PIL import Image
        for name,color in [('cap-a.png','steelblue'),('cap-b.png','seagreen')]:
            Image.new('RGB',(80,50),color).save(self.project/'assets'/name)
        fig={'schema':'report-figure-v1','id':'fig-cap','caption':'图2 示例图说明','kind':'image','src':'assets/cap-a.png','alt':'图2 示例图'}
        raw=(
            '# 题注退格\n\n'
            +fence('report-figure',fig)+'\n'
            +'| 项 | 值 |\n| --- | --- |\n| 123 | 456 |\n\n: 表题 {#tbl-cap}\n\n'
            +'::: {#fig-grp layout-ncol=2}\n\n![图3 子图甲](assets/cap-a.png)\n\n![子图乙](assets/cap-b.png)\n\n组图题\n\n:::\n'
        )
        p=self.page
        source(p,raw)
        p.wait_for_selector('#preview-content figcaption')
        # 1) Double-click figure caption, click inside textarea before '示例图说明', press Backspace 3x.
        p.locator('#preview-content .report-figure-wrap:not(.report-image-group) figcaption').dblclick()
        ta=p.locator('#preview-content .report-figure-wrap:not(.report-image-group) textarea.inline-caption-field')
        ta.wait_for()
        self.assertEqual(p.locator('#preview-content .doc-block.preview-object-selected').count(),0)
        ta.click()
        ta.evaluate('el=>el.setSelectionRange(3,3)')
        for _ in range(3):p.keyboard.press('Backspace')
        p.keyboard.press('Enter')
        p.wait_for_function("()=>document.querySelector('#markdown').sourceEditor.value.includes('\"示例图说明\"')&&!document.querySelector('#preview-content .report-figure-wrap:not(.report-image-group) figcaption').textContent.includes('图2')")
        self.assertIn('fig-cap',value(p))
        # 2) Ctrl+X inside caption textarea cuts selected text, never the whole figure.
        p.locator('#preview-content .report-figure-wrap:not(.report-image-group) figcaption').dblclick()
        ta=p.locator('#preview-content .report-figure-wrap:not(.report-image-group) textarea.inline-caption-field')
        ta.wait_for()
        ta.evaluate('el=>el.setSelectionRange(0,2)')
        p.keyboard.press('Control+x')
        p.keyboard.press('Enter')
        p.wait_for_function("()=>document.querySelector('#markdown').sourceEditor.value.includes('\"图说明\"')")
        self.assertIn('fig-cap',value(p))
        # 3) Double-click pipe table cell, press Backspace immediately -> keeps table and edits cell.
        p.locator("#preview-content td[data-cell-raw='123']").dblclick()
        p.locator('#preview-content textarea.inline-cell-field').wait_for()
        self.assertEqual(p.locator('#preview-content .doc-block.preview-object-selected').count(),0)
        p.keyboard.press('Backspace')
        p.keyboard.press('Enter')
        p.wait_for_function("()=>document.querySelector('#markdown').sourceEditor.value.includes('| 12 | 456 |')")
        self.assertIn('tbl-cap',value(p))
        # 4) Double-click image-group subcaption, click and Backspace -> keeps image group.
        p.locator('#preview-content .image-group-subcaption').first.dblclick()
        sub=p.locator('#preview-content .image-group-subcaption textarea.inline-caption-field')
        sub.wait_for()
        sub.click()
        sub.evaluate('el=>el.setSelectionRange(3,3)')
        for _ in range(3):p.keyboard.press('Backspace')
        p.keyboard.press('Enter')
        p.wait_for_function("()=>document.querySelector('#markdown').sourceEditor.value.includes('![子图甲](assets/cap-a.png)')&&!document.querySelector('#preview-content .image-group-subcaption').textContent.includes('图3')")
        self.assertIn('::: {#fig-grp layout-ncol=2}',value(p))
        # 5) Explicit single-click object selection (not editing) + Delete still deletes the object.
        p.locator('#preview-content .report-figure-wrap:not(.report-image-group) figcaption').click(position={'x':4,'y':4})
        p.wait_for_function("()=>document.querySelector('.preview-object-selected')!==null")
        p.keyboard.press('Delete')
        p.wait_for_function("()=>!document.querySelector('#markdown').sourceEditor.value.includes('fig-cap')")
        p.locator('#btn-undo').click()
        p.wait_for_function("()=>document.querySelector('#markdown').sourceEditor.value.includes('fig-cap')")
