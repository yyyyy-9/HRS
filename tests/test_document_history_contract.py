"""HRS-2.9: saved-version diff/read contracts and safe .history backup rotation."""
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))


class DocumentHistoryContract(unittest.TestCase):
    def test_diff_exact_crlf_clipping_and_coarse_fallback(self):
        from document_history import _diff

        self.assertEqual(
            _diff('a\nb\n', 'a\nb\n'),
            {'rows': [], 'added': 0, 'removed': 0, 'clipped': False, 'coarse': False},
        )
        # CRLF vs LF differs by line ending only: 0 line additions/removals.
        eol = _diff('a\r\nb\r\n', 'a\nb\n')
        self.assertEqual((eol['added'], eol['removed'], eol['rows']), (0, 0, []))

        basic = _diff('l1\nl2\nl3\n', 'l1\nl2-edit\nl3\nl4\n')
        self.assertEqual((basic['removed'], basic['added'], basic['clipped'], basic['coarse']), (1, 2, False, False))
        self.assertEqual(basic['rows'], [['-', 2, 'l2'], ['+', 2, 'l2-edit'], ['+', 4, 'l4']])

        # Clipping on >1200-char lines and >400 changed rows.
        long_line = _diff('x' * 1300 + '\n', 'y' * 1300 + '\n')
        self.assertTrue(long_line['clipped'])
        self.assertTrue(long_line['rows'][0][2].endswith('…'))
        self.assertEqual(len(long_line['rows'][0][2]), 1201)

        many = _diff('\n'.join(f'a{i}' for i in range(450)), '\n'.join(f'b{i}' for i in range(450)))
        self.assertTrue(many['clipped'])
        self.assertEqual(len(many['rows']), 400)
        self.assertEqual((many['removed'], many['added']), (450, 450))

        # Coarse fallback when interior edit product > 16_000_000.
        coarse = _diff('\n'.join(f'a{i}' for i in range(4100)), '\n'.join(f'b{i}' for i in range(4100)))
        self.assertTrue(coarse['coarse'])
        self.assertTrue(coarse['clipped'])

        with self.assertRaisesRegex(ValueError, '行数过多'):
            _diff('\n' * 500_001, 'x')

    def test_backup_rotation_keeps_30_valid_and_preserves_foreign_files(self):
        from project_commit import backup_report, read_backup, report_backups

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            report = folder / 'report.md'
            history = folder / '.history'
            history.mkdir()
            foreign_name = history / 'notes.md'
            foreign_name.write_bytes(b'keep me')
            bad_date = history / '20269999_999999_000000_12345678.md'
            bad_date.write_bytes(b'invalid date')
            tampered = history / '20200101_000000_000000_deadbeef.md'
            tampered.write_bytes(b'hash mismatch')

            for idx in range(35):
                report.write_text(f'# Version {idx}\n', encoding='utf8')
                backup_report(folder)

            valid = report_backups(folder)
            # Tampered matches the filename pattern (oldest timestamp), so it is listed
            # in report_backups() after the 30 valid backups, but rotation skips deleting it.
            valid_readable = []
            for path, _ in valid:
                try:
                    read_backup(path)
                    valid_readable.append(path)
                except ValueError:
                    pass
            self.assertEqual(len(valid_readable), 30)
            self.assertEqual(foreign_name.read_bytes(), b'keep me')
            self.assertEqual(bad_date.read_bytes(), b'invalid date')
            self.assertEqual(tampered.read_bytes(), b'hash mismatch')
            with self.assertRaisesRegex(ValueError, '不符'):
                read_backup(tampered)

    def test_inspect_document_project_and_direct_markdown_bom_crlf(self):
        from document_history import inspect_document
        from file_io import digest
        from markdown_file import MarkdownFiles
        from project_commit import backup_report

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            # 1. Project mode with backup + SHA-256 verification.
            proj = root / 'proj'
            proj.mkdir()
            report = proj / 'report.md'
            v1 = '# 报告\n\n第一版。\n'
            v2 = '# 报告\n\n第二版。\n'
            report.write_bytes(v1.encode('utf8'))
            backup_report(proj)
            report.write_bytes(v2.encode('utf8'))

            server = SimpleNamespace(
                project_path=lambda doc_id: proj if doc_id == 'a' * 32 else None,
                source_path=lambda doc_id: report if doc_id == 'a' * 32 else None,
            )
            with self.assertRaisesRegex(ValueError, '先保存'):
                inspect_document(server, 'new', {'action': 'list'})
            with self.assertRaisesRegex(ValueError, '未知版本操作'):
                inspect_document(server, 'a' * 32, {'action': 'delete'})

            rev = inspect_document(server, 'a' * 32, {'action': 'revision'})
            self.assertEqual(rev, {'ok': True, 'revision': digest(v2.encode('utf8'))})

            listed = inspect_document(server, 'a' * 32, {'action': 'list'})
            self.assertEqual(len(listed['items']), 1)
            backup_id = listed['items'][0]['id']

            cmp_disk = inspect_document(server, 'a' * 32, {'action': 'compare', 'version': 'disk', 'markdown': v2})
            self.assertTrue(cmp_disk['identical'])

            cmp_old = inspect_document(server, 'a' * 32, {'action': 'compare', 'version': backup_id, 'markdown': v2})
            self.assertFalse(cmp_old['identical'])
            self.assertEqual((cmp_old['removed'], cmp_old['added']), (1, 1))

            with self.assertRaisesRegex(ValueError, '已变化'):
                inspect_document(server, 'a' * 32, {'action': 'read', 'version': backup_id, 'sha256': '0' * 64})
            loaded = inspect_document(server, 'a' * 32, {'action': 'read', 'version': backup_id, 'sha256': cmp_old['sha256']})
            self.assertEqual(loaded['markdown'], v1)

            with self.assertRaisesRegex(ValueError, '不可用'):
                inspect_document(server, 'a' * 32, {'action': 'compare', 'version': '../report.md', 'markdown': v2})

            # 2. Direct Markdown mode with UTF-8 BOM + CRLF.
            direct = root / 'note.md'
            raw_v1 = b'\xef\xbb\xbf# Direct\r\n\r\nLine 1\r\n'
            direct.write_bytes(raw_v1)
            mdf = MarkdownFiles(root / 'ws')
            doc_id = mdf.register(direct)
            mdf.save(doc_id, '# Direct\r\n\r\nLine 1\r\nLine 2\r\n', digest(raw_v1))

            md_server = SimpleNamespace(
                project_path=lambda did: mdf.folder(did),
                source_path=lambda did: mdf.source(did),
            )
            md_list = inspect_document(md_server, doc_id, {'action': 'list'})
            self.assertEqual(len(md_list['items']), 1)
            md_cmp = inspect_document(
                md_server,
                doc_id,
                {'action': 'compare', 'version': md_list['items'][0]['id'], 'markdown': direct.read_bytes().decode('utf-8-sig')},
            )
            self.assertEqual((md_cmp['removed'], md_cmp['added']), (0, 1))
            md_read = inspect_document(
                md_server,
                doc_id,
                {'action': 'read', 'version': md_list['items'][0]['id'], 'sha256': md_cmp['sha256']},
            )
            self.assertEqual(md_read['markdown'], '# Direct\r\n\r\nLine 1\r\n')

    def test_diff_context_hunks_heading_labels_and_validation(self):
        from document_history import _diff, inspect_document

        old = (
            '# 报告标题\n'
            '## 第一章 引言\n'
            '```md\n'
            '## 代码块内假标题\n'
            '```\n'
            '第一行上下文。\n'
            '第二行上下文。\n'
            '旧参数 10 nm。\n'
            '第三行上下文。\n'
            '第四行上下文。\n'
            '第五行分隔。\n'
            '第六行分隔。\n'
            '## 第二章 结论 {#sec-end}\n'
            '尾段上文。\n'
            '尾段旧文。\n'
        )
        new = old.replace('旧参数 10 nm。', '新参数 12 nm。').replace('尾段旧文。\n', '')
        diff = _diff(old, new, context=2)
        self.assertEqual((diff['removed'], diff['added'], diff['clipped']), (2, 1, False))
        hunks = [row for row in diff['rows'] if row[0] == '@']
        self.assertEqual(len(hunks), 2)
        # First hunk must attribute to ## 第一章 引言 (NOT the fenced-code fake heading).
        self.assertIn('## 第一章 引言', hunks[0][2])
        self.assertEqual(hunks[0][1], 8)
        # Second hunk (deletion at EOF) must attribute to ## 第二章 结论 (without {#sec-end}) and clamp anchor cleanly.
        self.assertIn('## 第二章 结论', hunks[1][2])
        self.assertNotIn('{#sec-end}', hunks[1][2])
        self.assertLessEqual(hunks[1][1], len(new.splitlines()))
        ctx_texts = [row[2] for row in diff['rows'] if row[0] == ' ']
        self.assertIn('第一行上下文。', ctx_texts)
        self.assertIn('第三行上下文。', ctx_texts)
        self.assertIn('尾段上文。', ctx_texts)
        # HRS-2.10.1: use each edit's current coordinates, even inside one hunk.
        self.assertEqual(diff['removed_targets'], {8: 8, 15: 14})
        merged = _diff('a\nb\nc\nd\ne\nf\ng\n', 'a\nB\nd\nE\nF\ng\n', context=2)
        self.assertEqual(merged['removed_targets'], {2: 2, 3: 2, 5: 4, 6: 5})
        self.assertEqual(_diff('a\nb\nc', 'a\nc', context=2)['removed_targets'], {2: 2})
        self.assertEqual(_diff('a\nb', '', context=2)['removed_targets'], {1: 1, 2: 1})

        # Invalid context values are rejected at API boundary.
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp).resolve()
            report = proj / 'report.md'
            report.write_text(old, encoding='utf8')
            server = SimpleNamespace(
                project_path=lambda doc_id: proj,
                source_path=lambda doc_id: report,
            )
            for bad in (-1, 6, True, '2'):
                with self.assertRaisesRegex(ValueError, '上下文'):
                    inspect_document(server, 'a' * 32, {'action': 'compare', 'version': 'disk', 'markdown': new, 'context': bad})
            ok = inspect_document(server, 'a' * 32, {'action': 'compare', 'version': 'disk', 'markdown': new, 'context': 2})
            self.assertEqual([r for r in ok['rows'] if r[0] == '@'][0][1], 8)


if __name__ == '__main__':
    unittest.main()
