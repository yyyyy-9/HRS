"""Word import/export diagnostic notice loading and deduplication for Studio."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from file_io import digest
from project_workspace import is_link
from word_export import read_notices_ack, saved_export_notices

ROUTINE_IMPORT_CODES = {
    'WORD_STRUCTURE_REVIEW_RETAINED',
    'WORD_EDITOR_MARKER_IGNORED',
    'WORD_TEMPLATE_FRONT_MATTER_SKIPPED',
    'STATIC_CAPTION_NUMBER_NORMALIZED',
    'WORD_EQUATION_NUMBER_NORMALIZED',
    'WORD_INLINE_ROW_AS_GROUP',
    'WORD_IMAGE_TABLE_AS_GROUP',
    'WORD_IMAGE_TABLE_AS_FIGURE',
    'EXPLICIT_WORD_GROUP_APPLIED',
}


def read_word_import_notices(folder: Path | None) -> list[dict[str, Any]]:
    if folder is None:
        return []
    import_path = Path(folder) / 'word-import.json'
    if not import_path.is_file() or is_link(import_path):
        return []
    try:
        receipt = json.loads(import_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    if not isinstance(receipt, dict):
        return []
    raw_sha = receipt.get('markdown_sha256')
    import_sha = raw_sha if isinstance(raw_sha, str) and len(raw_sha) == 64 else None
    ack = read_notices_ack(folder)
    if (import_sha and ack.get('import_sha256') == import_sha) or (
        not import_sha and ack.get('import_acknowledged') is True
    ):
        return []
    rec_path = Path(folder) / 'word-recognition.json'
    review: list[Any] = []
    if rec_path.is_file() and not is_link(rec_path):
        try:
            rec_data = json.loads(rec_path.read_text(encoding='utf-8'))
            if isinstance(rec_data, dict) and isinstance(rec_data.get('review'), list):
                review = rec_data['review']
        except (OSError, ValueError):
            review = []
    notices: list[dict[str, Any]] = []
    seen: set[str] = set()

    def dest_label(item: dict[str, Any]) -> str:
        anchor = item.get('anchor') or item.get('doc_location')
        parts = [item.get('target'), f'#{anchor}' if anchor else '']
        return ' · '.join(p for p in parts if p)

    for item in review:
        if not isinstance(item, dict):
            continue
        codes = [c for c in (item.get('evidence') or []) if isinstance(c, str)]
        code = codes[0] if codes else 'WORD_IMPORT_REVIEW'
        block = str(item.get('block') or '')
        for c in codes:
            seen.add(f'{block}|{c}')
        dest = dest_label(item)
        text = str(item.get('text') or '').strip()
        msg = f"{block or '导入'}：{text}"
        if codes:
            msg += f"（{'、'.join(codes)}）"
        if dest:
            msg += f' · 原目标：{dest}'
        notices.append({
            'code': code,
            'block': block,
            'message': msg,
            'evidence': codes,
            'text': text,
            'query': text[:80],
            'source_range': item.get('source_range'),
            'source': 'word-import',
            **({'source_sha256': import_sha} if import_sha else {}),
        })

    for item in receipt.get('diagnostics') or []:
        if not isinstance(item, dict):
            continue
        code = str(item.get('code') or '')
        if not code or code in ROUTINE_IMPORT_CODES:
            continue
        block = str(item.get('block') or item.get('line') or '')
        if f'{block}|{code}' in seen:
            continue
        dest = dest_label(item)
        text = str(item.get('message') or item.get('text') or '').strip()
        parts = [p for p in (block, code, text, f'原目标：{dest}' if dest else '') if p]
        notices.append({
            'code': code,
            'block': block,
            'line': item.get('line') if isinstance(item.get('line'), int) else None,
            'message': ' · '.join(parts),
            'display_text': ' · '.join(parts[2:]),
            'query': str(item.get('text') or text)[:80],
            'source': 'word-import',
            **({'source_sha256': import_sha} if import_sha else {}),
        })
    return notices


def load_word_notices(folder: Path | None, raw_markdown: bytes) -> list[dict[str, Any]]:
    clean_sha = digest(raw_markdown.removeprefix(b'\xef\xbb\xbf'))
    return read_word_import_notices(folder) + saved_export_notices(folder, clean_sha)
