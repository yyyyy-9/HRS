"""Word UI adapter boundaries; the existing converter is exercised by the UI suite."""
from pathlib import Path
from contextlib import contextmanager,redirect_stdout
import io,time
import json,os,subprocess,sys,tempfile,threading,unittest,urllib.request,urllib.error,zipfile
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'app'))
from studio import StudioServer,Handler,digest
from word_export import WordExport,check_template,runtime_paths,WORD_WORKER_TIMEOUT_SECONDS
from word_import import selected_source


@contextmanager
def held_word_file(path,allow_read=True):
    """Real Windows sharing; neither mode grants deletion to another handle."""
    import ctypes
    from ctypes import wintypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]
    kernel.CreateFileW.restype=wintypes.HANDLE;kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    handle=kernel.CreateFileW(str(path),0x80000000,3 if allow_read else 0,None,3,0x80,None)
    if handle==ctypes.c_void_p(-1).value:raise ctypes.WinError(ctypes.get_last_error())
    try:yield
    finally:kernel.CloseHandle(handle)


class WordBoundaries(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='hrs-word-boundary-');self.root=Path(self.tmp.name).resolve()
        self.project=self.root/'project';self.project.mkdir();self.raw=b'# Source\n\n## Chapter\n'
        (self.project/'report.md').write_bytes(self.raw)
        class Quiet(Handler):
            def log_message(self,*args):pass
        self.server=StudioServer(('127.0.0.1',0),self.project,self.root/'workspace');self.server.RequestHandlerClass=Quiet
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.base=f'http://127.0.0.1:{self.server.server_port}'
        self.payload={'document_id':'legacy','draft_id':'d'*32,'revision':digest(self.raw),'markdown':self.raw.decode(),'filename':'UI导出'}

    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join(3);self.tmp.cleanup()

    def post(self,action,data=None,authorized=True):
        headers={'Content-Type':'application/json','Origin':self.base}
        if authorized:headers['X-HRS-Project-Action']='user-action'
        req=urllib.request.Request(self.base+'/api/word/'+action,data=json.dumps(data or self.payload).encode(),headers=headers)
        try:response=urllib.request.urlopen(req)
        except urllib.error.HTTPError as error:response=error
        with response:return response.status,json.loads(response.read())

    def test_native_path_authority_and_engineering_checks(self):
        self.assertEqual(self.post('options',authorized=False)[0],403)
        status,result=self.post('prepare',{**self.payload,'template_token':'C:/arbitrary.docx'})
        self.assertEqual(status,400);self.assertIn('模板选择',result['error'])
        for source in ['# A\n\n# B\n','# A\n\n## B\n\n#### Jump\n']:
            status,result=self.post('prepare',{**self.payload,'markdown':source,'render_profile':'free'})
            self.assertEqual(status,400);self.assertFalse(result['ok'])
        self.assertEqual((self.project/'report.md').read_bytes(),self.raw)
        self.assertEqual(list((self.project/'output').iterdir()),[])

    def test_template_token_binding_snapshot_and_persistence(self):
        path=self.root/'模板.docx'
        with zipfile.ZipFile(path,'w') as archive:
            archive.writestr('word/document.xml','<x/>');archive.writestr('word/styles.xml','<x/>')
        exporter=self.server.word_export;selected=exporter.select_template('one',path)
        token=selected['template_token']
        with self.assertRaisesRegex(ValueError,'不属于'):exporter.template('two',token)
        self.assertEqual(exporter.template('one',token)[0],path)
        exporter.remember('one',path)
        restored=WordExport(ROOT/'app',self.server.workspace)
        self.assertEqual(restored.template('one','saved')[0],path)
        with path.open('ab') as stream:stream.write(b'changed')
        with self.assertRaisesRegex(RuntimeError,'已经改变'):exporter.template('one',token)
        exporter.remember('one',None)
        with self.assertRaises(ValueError):exporter.template('one','saved')
        with self.assertRaises(ValueError):check_template(self.project/'report.md')

    def test_missing_runtime_and_revision_fail_without_source_changes(self):
        # WORD-MATH-PERF-03: Word's advertised HTTP wait must outlive its worker;
        # a worker timeout remains a failure and cannot alter the source.
        self.assertGreater(self.post('options')[1]['request_timeout_ms'],WORD_WORKER_TIMEOUT_SECONDS*1000)
        with self.assertRaises(ValueError):runtime_paths(self.root)
        with patch.object(self.server.word_export,'runtime',return_value=None):
            status,result=self.post('prepare');self.assertEqual(status,400);self.assertIn('Word',result['error'])
        status,result=self.post('prepare',{**self.payload,'revision':'0'*64})
        self.assertEqual(status,409);self.assertIn('版本已经变化',result['error'])
        self.assertFalse(self.server.word_export.running.locked())
        self.assertEqual((self.project/'report.md').read_bytes(),self.raw)
        self.assertEqual(list((self.project/'output').iterdir()),[])
        exporter=self.server.word_export
        runtime={'bridge':self.root,'wps':self.root,'libs':None,'python':Path(sys.executable),'root':self.root}
        with patch.object(exporter,'runtime',return_value=runtime),patch.object(exporter,'pandoc',return_value=None),patch('word_export.subprocess.run',side_effect=subprocess.TimeoutExpired('worker',WORD_WORKER_TIMEOUT_SECONDS)) as invoked:
            with self.assertRaisesRegex(RuntimeError,'Word 导出超过'):
                exporter._worker(self.root/'snapshot',None,None,False,action='convert')
        self.assertEqual(invoked.call_args.kwargs['timeout'],WORD_WORKER_TIMEOUT_SECONDS)
        self.assertEqual((self.project/'report.md').read_bytes(),self.raw)

    def test_word_import_requires_native_selection_origin_and_valid_session(self):
        """WORD-IMPORT-UI-01: browser paths and foreign-origin writes are refused."""
        def request(action,body,authorized=True):
            headers={'Content-Type':'application/json','Origin':self.base}
            if authorized:headers['X-HRS-Project-Action']='user-action'
            req=urllib.request.Request(self.base+'/api/import/word/'+action,data=json.dumps(body).encode(),headers=headers)
            try:response=urllib.request.urlopen(req)
            except urllib.error.HTTPError as error:response=error
            with response:return response.status,json.loads(response.read())
        with patch('studio.pick_import_file') as picker:
            for action in ('start','step','finish','cancel'):
                self.assertEqual(request(action,{},False)[0],403)
            self.assertEqual(request('start',{'source':'C:/arbitrary.docx'})[0],400)
            self.assertEqual(request('finish',{'job_token':'unknown','target':'C:/arbitrary'})[0],400)
            self.assertEqual(request('step',{'job_token':'unknown'})[0],400)
            picker.assert_not_called()
        self.assertFalse(self.server.word_import.jobs)
        self.assertEqual((self.project/'report.md').read_bytes(),self.raw)

    def test_word_import_source_zip_and_companion_limits(self):
        """A bounded frozen DOCX is required before starting native conversion."""
        path=self.root/'输入.docx';path.write_bytes(b'not a zip')
        with self.assertRaisesRegex(ValueError,'不是可读取'):selected_source(path)
        def docx(data=b'<x/>'):
            with zipfile.ZipFile(path,'w') as archive:
                archive.writestr('[Content_Types].xml','<x/>');archive.writestr('word/document.xml',data)
        docx();original=path.read_bytes()
        self.assertEqual(selected_source(path)[1:],(original,None))
        mapping=Path(str(path)+'.hrs-bridge.json');mapping.write_bytes(b'{"source":"mapping"}')
        self.assertEqual(selected_source(path)[2],mapping.read_bytes())
        with patch('word_import.MAX_EXPANDED_BYTES',2):
            with self.assertRaisesRegex(ValueError,'展开超过'):selected_source(path)
        with patch('word_import.MAX_DOCX_BYTES',len(original)-1):
            with self.assertRaisesRegex(ValueError,'超过 64'):selected_source(path)
        self.assertEqual(path.read_bytes(),original)

    def test_project_copy_keeps_empty_assets_and_output_and_never_overwrites(self):
        from project_workspace import copy_project_tree
        target=self.root/'copied'
        copy_project_tree(self.project,target)
        self.assertTrue((target/'assets').is_dir());self.assertTrue((target/'output').is_dir())
        self.assertEqual((target/'report.md').read_bytes(),self.raw)
        with self.assertRaisesRegex(ValueError,'拒绝覆盖'):copy_project_tree(self.project,target)

    def staged_import(self):
        """Only conversion is pre-staged; actual source recheck/copy/registration run."""
        from unittest.mock import Mock
        temporary=tempfile.TemporaryDirectory(prefix='hrs-import-access-',dir=self.root)
        self.addCleanup(temporary.cleanup);folder=Path(temporary.name);word=self.root/'chosen.docx'
        with zipfile.ZipFile(word,'w') as archive:
            archive.writestr('[Content_Types].xml','<x/>');archive.writestr('word/document.xml','<x/>')
        frozen=folder/'input.docx';frozen.write_bytes(word.read_bytes())
        project=folder/'project';(project/'assets').mkdir(parents=True);(project/'output').mkdir()
        (project/'report.md').write_bytes(b'# Imported\n');(project/'output/word-import-source.docx').write_bytes(word.read_bytes())
        request=folder/'request.json';request.write_text(json.dumps({'source':str(word)}),encoding='utf8')
        owner=Mock();owner.is_alive.return_value=False
        importer=self.server.word_import;token='access-test'
        importer.jobs[token]={'at':time.monotonic(),'state':'ready','source':word,'sha256':digest(word.read_bytes()),
            'mapping_sha256':None,'temporary':temporary,'request':request,'runtime':{'python':Path(sys.executable),'root':ROOT},
            'files':{p.relative_to(project).as_posix():digest(p.read_bytes()) for p in project.rglob('*') if p.is_file()},
            'receipt':{'status':'COMPLETE'},'expiry':Mock(),'thread':owner,'process':None,
            'cancelled':threading.Event(),'wake':threading.Event()}
        return importer,token,folder,project,self.root/'imported'

    @unittest.skipUnless(os.name=='nt','Windows file sharing semantics')
    def test_locked_temporary_does_not_turn_a_saved_import_into_failure(self):
        """WORD-IMPORT-ACCESS-01: successful commit survives denied temp deletion."""
        importer,token,folder,project,target=self.staged_import()
        with held_word_file(folder/'input.docx'):
            result=importer.commit(token,target,lambda path:'imported-id')
            self.assertEqual(result['document_id'],'imported-id')
            self.assertTrue(result['cleanup_pending']);self.assertTrue(folder.exists())
        importer.close();self.assertFalse(folder.exists())
        self.assertEqual((target/'report.md').read_bytes(),b'# Imported\n')
        self.assertEqual((self.project/'report.md').read_bytes(),self.raw)

    def test_import_commit_never_reads_or_copies_word_in_the_host(self):
        """Source/project fingerprints and project copy belong to the same conversion Python."""
        importer,token,folder,project,target=self.staged_import()
        original=Path.read_bytes
        def read(path):
            if path.suffix.lower()=='.docx':raise AssertionError('Host must not read Word bytes')
            return original(path)
        with patch('word_import.Path.read_bytes',read),patch('word_import.copy_project_tree',side_effect=AssertionError('Host must not copy project')):
            result=importer.commit(token,target,lambda path:'imported-id')
        self.assertEqual(result['document_id'],'imported-id');self.assertFalse(folder.exists())
        self.assertEqual((target/'output/word-import-source.docx').read_bytes(),(self.root/'chosen.docx').read_bytes())

    def test_changed_staged_project_still_refuses_commit_without_overwriting(self):
        importer,token,folder,project,target=self.staged_import();(project/'report.md').write_bytes(b'# Changed\n')
        with self.assertRaisesRegex(RuntimeError,'暂存内容已变化'):importer.commit(token,target,lambda path:'id')
        self.assertFalse(target.exists());self.assertEqual((self.project/'report.md').read_bytes(),self.raw)

    @unittest.skipUnless(os.name=='nt','Windows file sharing semantics')
    def test_worker_read_denial_reports_source_stage_and_original_error(self):
        import word_import
        importer,token,folder,project,target=self.staged_import();wire=io.StringIO()
        with held_word_file(self.root/'chosen.docx',allow_read=False),redirect_stdout(wire):word_import.worker(folder/'request.json')
        reply=json.loads(wire.getvalue());self.assertFalse(reply['ok'])
        self.assertEqual(reply['details']['stage'],'source_read');self.assertEqual(reply['details']['errno'],13)
        self.assertIn('读取所选Word',reply['error']);self.assertEqual((self.project/'report.md').read_bytes(),self.raw)

    @unittest.skipUnless(os.name=='nt','Windows file sharing semantics')
    def test_worker_write_denial_identifies_snapshot_not_source(self):
        import word_import
        importer,token,folder,project,target=self.staged_import();request=folder/'request.json'
        request.write_text(json.dumps({'source':str(self.root/'chosen.docx'),'frozen':str(folder/'input.docx')}),encoding='utf8')
        wire=io.StringIO()
        with held_word_file(folder/'input.docx',allow_read=False),redirect_stdout(wire):word_import.worker(request)
        reply=json.loads(wire.getvalue());self.assertFalse(reply['ok'])
        self.assertEqual(reply['details']['stage'],'snapshot_write');self.assertEqual(reply['details']['errno'],13)
        self.assertIn('写入导入快照',reply['error']);self.assertTrue((self.root/'chosen.docx').is_file())


class MathLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bridge_root = str(ROOT / 'components' / 'hrs-wps-bridge')
        if bridge_root not in sys.path:
            sys.path.insert(0, bridge_root)
        from hrs_bridge.math_layout import split_display_math
        cls.split = staticmethod(split_display_math)

    def test_respects_explicit_multiline_and_short_equations(self):
        # HRS-2.9 WORD-MATH: a cut cannot turn the end of a TeX comment into data.
        commented = 'x=1 % ' + ' + '.join(['777777', '888888', '999999'] * 3) + '\n + 2'
        self.assertEqual(self.split(commented, max_em=10.0), [commented])
        escaped = r'a=10\%+20\%+30\%+40\%+50\%+60\%'
        self.assertGreater(len(self.split(escaped, max_em=10.0)), 1)
        # Unbraced top-level style/macro declarations stay intact, while braced
        # local style groups ({\rm ...}, {\bf ...}, {\displaystyle ...}) still split.
        bare_rm = r'\rm a_1 + a_2 + a_3 + a_4 + a_5 + a_6 + a_7 + a_8 + a_9 + a_{10}'
        self.assertEqual(self.split(bare_rm, max_em=10.0), [bare_rm])
        macro_def = r'{\def\x{a}} \x_1 + \x_2 + \x_3 + \x_4 + \x_5 + \x_6 + \x_7'
        self.assertEqual(self.split(macro_def, max_em=10.0), [macro_def])
        braced_rm = r'\Phi_{\rm total}(x) = \Phi_{\rm static}(x) + \Delta\Phi_{\rm thermal}(x) + \Delta\Phi_{\rm dynamic}(x) + \Delta\Phi_{\rm residual}(x)'
        self.assertGreater(len(self.split(braced_rm, max_em=26.8)), 1)
        braced_bf = r'{\bf E}(r,t) = {\bf E}_0 \exp(i{\bf k}\cdot{\bf r} - i\omega t) + {\bf E}_1 \exp(i{\bf k}_1\cdot{\bf r} - i\omega_1 t)'
        self.assertGreater(len(self.split(braced_bf, max_em=26.8)), 1)
        braced_disp = r'S(z) = {\displaystyle \frac{|h_{\mathrm{chief}}(z)|}{|r_{\mathrm{marg}}(z)|}}, \qquad \mathrm{SAR}(z) = \mathrm{sign}(h_{\mathrm{chief}}(z)) \frac{|r_{\mathrm{marg}}(z)|}{|h_{\mathrm{chief}}(z)| + |r_{\mathrm{marg}}(z)|}'
        self.assertGreater(len(self.split(braced_disp, max_em=26.8)), 1)
        aligned = r'\begin{aligned}a &= b + c + d + e + f + g \\ &= h + i + j + k + l\end{aligned}'
        self.assertEqual(self.split(aligned, max_em=10.0), [aligned])
        manual = r'a = b + c + d + e + f \\ g = h + i + j + k'
        self.assertEqual(self.split(manual, max_em=10.0), [manual])
        short = r'\mathbf{c}_0 = -(\mathbf{A}_0^\top \mathbf{A}_0 + \lambda\mathbf{I})^{-1}\mathbf{A}_0^\top \mathbf{w}_0'
        self.assertEqual(self.split(short, max_em=26.8), [short])

    def test_semantic_break_priorities_and_delimiter_safety(self):
        # Clause separator (, \qquad) breaks cleanly after comma.
        clauses = (r'\Phi_f^*(x_s, y_s) = \bar{\Phi}^*(x_s, y_s) + \Delta\Phi_f^*(x_s, y_s), \qquad '
                   r'\bar{\Phi}^*(x_s, y_s) \equiv \sum_{f=1}^{M} w_f\,\Phi_f^*(x_s, y_s), \qquad '
                   r'\sum_{f=1}^{M} w_f\,\Delta\Phi_f^*(x_s, y_s) \equiv 0')
        lines = self.split(clauses, max_em=26.8)
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].endswith(','))
        self.assertTrue(lines[1].startswith(r'\bar{\Phi}^*'))

        # \big(...) inside \underbrace must not corrupt outer paren depth for subsequent + breaks.
        pushpull = (r'\Phi_{\mathrm{eff}}(\mathbf{u}, \boldsymbol{\theta}_f) '
                    r'= \Phi_1\!\left(\mathbf{u}-\tfrac{\Delta z}{2}\boldsymbol{\theta}_f\right) '
                    r'+ \Phi_2\!\left(\mathbf{u}+\tfrac{\Delta z}{2}\boldsymbol{\theta}_f\right) '
                    r'= \underbrace{\Phi_+(\mathbf{u})}_{\text{共模}} '
                    r'\;-\; \underbrace{\Delta z\,\big(\boldsymbol{\theta}_f \cdot \nabla_{\mathbf{u}}\Phi_-(\mathbf{u})\big)}_{\text{线性}} '
                    r'\;+\; \frac{(\Delta z)^2}{8}\sum_{i,j}\theta_{f,i}\theta_{f,j}\,\partial_{u_i u_j}^2 \Phi_+(\mathbf{u}) '
                    r'\;+\; O\!\big((\Delta z\,\theta_f)^3\big)')
        p_lines = self.split(pushpull, max_em=26.8)
        self.assertEqual(len(p_lines), 3)
        self.assertTrue(p_lines[1].startswith('='))
        self.assertTrue(p_lines[2].startswith('+'))

        # Never breaks inside \frac or \left(...\right).
        nested = r'y = \frac{a_1 + a_2 + a_3 + a_4 + a_5 + a_6}{b_1 + b_2 + b_3} + \left(c_1 + c_2 + c_3 + c_4\right)'
        n_lines = self.split(nested, max_em=14.0)
        self.assertEqual(len(n_lines), 2)
        self.assertTrue(n_lines[1].startswith(r'+ \left('))

    def test_bookmark_regions_preserves_empty_left_cell_after_wps_relocation(self):
        """WPS SaveAs moves HB_* inside cell 0's empty <w:p>; slicing must keep all 3 cells."""
        import ast
        from copy import deepcopy
        from types import SimpleNamespace
        from lxml import etree as E

        W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
        N = {'w': W}
        qn = lambda tag: f'{{{W}}}{tag[2:]}'
        el = lambda tag, **attrs: E.Element(qn(tag), {qn('w:' + k): str(v) for k, v in attrs.items()})

        try:
            from hrs_bridge.ooxml import bookmark_regions
        except ModuleNotFoundError:
            src_path = ROOT / 'components/hrs-wps-bridge/hrs_bridge/ooxml.py'
            tree = ast.parse(src_path.read_text('utf8'))
            fn_node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'bookmark_regions')
            ns = {'E': E, 'deepcopy': deepcopy, 'qn': qn, 'BridgeError': RuntimeError}
            exec(compile(ast.Module(body=[fn_node], type_ignores=[]), str(src_path), 'exec'), ns)
            bookmark_regions = ns['bookmark_regions']

        body = el('w:body')
        body.append(el('w:bookmarkStart', id=1, name='HBD_test'))
        tbl = E.SubElement(body, qn('w:tbl'))
        tr = E.SubElement(tbl, qn('w:tr'))
        c0_p = E.SubElement(E.SubElement(tr, qn('w:tc')), qn('w:p'))
        c0_p.append(el('w:bookmarkStart', id=2, name='HB_test_0'))
        c1_t = E.SubElement(E.SubElement(E.SubElement(E.SubElement(tr, qn('w:tc')), qn('w:p')), qn('w:r')), qn('w:t'))
        c1_t.text = 'x=1'
        c2_p = E.SubElement(E.SubElement(tr, qn('w:tc')), qn('w:p'))
        c2_t = E.SubElement(E.SubElement(c2_p, qn('w:r')), qn('w:t'))
        c2_t.text = '（1）'
        c2_p.append(el('w:bookmarkEnd', id=2))
        body.append(el('w:bookmarkEnd', id=1))
        body.append(el('w:sectPr'))

        doc = SimpleNamespace(_element=SimpleNamespace(body=body))
        regions = bookmark_regions(doc, 'HBD_test')
        self.assertEqual(len(regions['HB_test_0']), 1)
        self.assertEqual(len(regions['HB_test_0'][0].xpath('./w:tr[1]/w:tc', namespaces=N)), 3)

    def test_locate_reviews_binds_multiple_utf16_ranges_including_footnotes(self):
        """Duplicate review markers in body and footnote definitions get distinct UTF-16 spans."""
        import ast

        try:
            from hrs_bridge.docx_import import _locate_reviews
        except ModuleNotFoundError:
            src_path = ROOT / 'components/hrs-wps-bridge/hrs_bridge/docx_import.py'
            tree = ast.parse(src_path.read_text('utf8'))
            nodes = [
                n for n in tree.body
                if (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == '_REVIEW_MARKERS' for t in n.targets))
                or (isinstance(n, ast.FunctionDef) and n.name == '_locate_reviews')
            ]
            ns = {}
            exec(compile(ast.Module(body=nodes, type_ignores=[]), str(src_path), 'exec'), ns)
            _locate_reviews = ns['_locate_reviews']

        marker = '【公式待确认，见源 Word】'
        chunks = [
            f'首段😀：{marker} 与第二个 {marker}',
            '普通段落',
            f'[^n1]: 脚注说明 {marker}',
        ]
        offsets, offset = [], 0
        for source in chunks:
            offsets.append(offset)
            offset += len(source.encode('utf-16-le')) // 2 + 1
        d1 = {'code': 'WORD_MATH_RETAINED_IN_SOURCE', 'review': True}
        d2 = {'code': 'WORD_MATH_RETAINED_IN_SOURCE', 'review': True}
        d3 = {'code': 'WORD_MATH_RETAINED_IN_SOURCE', 'review': True}
        _locate_reviews(chunks, offsets, [(0, 1, [d1, d2]), (2, 3, [d3])])
        joined = '\n'.join(chunks)
        joined_u16 = joined.encode('utf-16-le')
        for item in (d1, d2, d3):
            sr = item['source_range']
            extracted = joined_u16[sr['start'] * 2:sr['end'] * 2].decode('utf-16-le')
            self.assertEqual(extracted, marker)
        self.assertLess(d1['source_range']['start'], d2['source_range']['start'])
        self.assertLess(d2['source_range']['start'], d3['source_range']['start'])


if __name__=='__main__':unittest.main()
