"""A0 read-only, local Agent interface for HTML Report Studio.

This is not an HTTP RPC, mutation API, autonomous editor, or DOCX compiler.
All commands write JSON to stdout only; source and assets are never modified.
Usage: python agent_readonly.py objects /path/to/report.md
       python agent_readonly.py get /path/to/project --id tbl-example
       python agent_readonly.py outline /path/to/report.md
       python agent_readonly.py get-block /path/to/report.md --index 0 --expect-sha256 <outline snapshot text_utf8_sha256>
       python agent_readonly.py get-section /path/to/project --section "实验结果"
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import sys

from report_contract import analyze, unreferenced_objects
from section_operations import SectionLookupError, locate, sections

VERSION = 'hrs-agent-read-v1'
BLOCKED_DIAGNOSTICS = {'UNSUPPORTED_OBJECT_FIELDS'}


def _section_metadata(sec, objects):
    return {
        **{k: sec[k] for k in ('index', 'level', 'text', 'path', 'line', 'start', 'bodyStart', 'end')},
        'id': sec.get('id'), 'numbered': sec.get('numbered', False),
        'bodyUtf16Length': sec['end'] - sec['bodyStart'],
        'objectIds': [b['id'] for b in objects if sec['bodyStart'] <= b['start'] and b['end'] <= sec['end']],
    }


def _read_section(ir, base, path, section_id, section_index, expected):
    try:
        sec = locate(ir, path, section_id=section_id, section_index=section_index, expected_sha256=expected)
    except SectionLookupError as exc:
        base.update(found=False, ambiguous=exc.code in ('AMBIGUOUS_SECTION', 'AMBIGUOUS_ID'),
                    lookupStatus=exc.code)
        if path is not None:
            base['sectionPath'] = path
        if section_id is not None:
            base['id'] = section_id
        if section_index is not None:
            base['sectionIndex'] = section_index
        if exc.candidates:
            base['candidates'] = [item['path'] for item in exc.candidates]
            base['candidateDetails'] = [
                {**{k: item[k] for k in ('path', 'line', 'index')}, 'id': item.get('id')}
                for item in exc.candidates
            ]
        if exc.code != 'MISSING_SECTION':
            base['ok'] = False
            base['errors'].append({'severity': 'error', 'code': exc.code, 'message': exc.message})
        return
    blocks = [b for b in ir['blocks'] if sec['bodyStart'] <= b['start'] and b['end'] <= sec['end']]
    body = ''.join(b['source'] for b in blocks)
    objects = (b for b in blocks if b.get('id') and b['type'] != 'heading')
    base.update(found=True, ambiguous=False, lookupStatus='FOUND',
                section={**_section_metadata(sec, objects), 'source': sec['source'] + body, 'body': body})


def project(ir: dict, action: str = 'summary', object_id: str | None = None,
            block_index: int | None = None, expected_sha256: str | None = None,
            section_path: list[str] | None = None, section_index: int | None = None) -> dict:
    """Expose a stable JSON projection, preserving snapshot and error state."""
    safe = ir['ok'] and not any(d['code'] in BLOCKED_DIAGNOSTICS for d in ir['diagnostics'])
    base = {
        'schema': VERSION,
        'source_format': ir['source_format'],
        'offset_unit': ir['offset_unit'],
        'snapshot': ir['source_snapshot'],
        'ok': ir['ok'],
        'sourceContractValid': safe,
        'safeToCompile': False,
        'preflight': {'scope':'source-contract', 'complete':False, 'next':'hrs check SOURCE --render-profile engineering'},
        'errors': [d for d in ir['diagnostics'] if d['severity'] == 'error'],
        'warnings': [d for d in ir['diagnostics'] if d['severity'] != 'error'],
    }
    if section_index is not None and action != 'get-section':
        raise ValueError('section_index requires get-section')
    if action == 'summary':
        base.update({'stats': ir['stats'], 'objectCount': len(ir['objects']['entries']),
                     'referenceCount': len(ir['references']),
                     'unreferenced_objects': unreferenced_objects(ir)})
    elif action == 'objects':
        base['objects'] = ir['objects']['entries']
    elif action == 'references':
        base['references'] = ir['references']
    elif action == 'diagnostics':
        base['diagnostics'] = ir['diagnostics']
    elif action == 'outline':
        # Even without a persistent object ID, equation/heading/table blocks
        # can be inspected by snapshot-scoped UTF-16 source ranges. Indices
        # MUST NOT be treated as stable identifiers after a document edit.
        base['blocks'] = [
            {'index': i, 'type': block['type'], 'line': block['line'],
             'start': block['start'], 'end': block['end'],
             'id': block.get('id'), 'numbered': block.get('numbered', False),
             **({'level': block['level']} if 'level' in block else {}),
             **({'text': block['text']} if 'text' in block else {}),
             **({'caption': block['data'].get('caption')} if isinstance(block.get('data'), dict) and 'caption' in block['data'] else {}),
             **({'sourceKind': block['sourceKind']} if 'sourceKind' in block else {}),
             **({'delimiter': block['delimiter']} if 'delimiter' in block else {})}
            for i, block in enumerate(ir['blocks'])]
    elif action == 'sections':
        objects = [b for b in ir['blocks'] if b.get('id') and b['type'] != 'heading']
        base['sections'] = [_section_metadata(sec, objects) for sec in sections(ir)]
    elif action == 'get-section':
        if block_index is not None:
            raise ValueError('Use section_index for a section, not a block index')
        _read_section(ir, base, section_path, object_id, section_index, expected_sha256)
    elif action == 'get-block':
        # Indices are not identities. Do not ever disclose a new block to a
        # caller holding an index from another document revision.
        current = ir['source_snapshot']['text_utf8_sha256']
        if expected_sha256 is None:
            base.update({'ok': False, 'found': False, 'index': block_index,
                         'lookupStatus':'MISSING_SNAPSHOT_PRECONDITION'})
        elif expected_sha256 != current:
            base.update({'ok': False, 'found': False, 'index': block_index,
                         'lookupStatus':'STALE_SNAPSHOT'})
        elif block_index is None or block_index < 0 or block_index >= len(ir['blocks']):
            base.update({'found': False, 'index': block_index, 'lookupStatus':'NOT_FOUND'})
        else:
            base.update({'found': True, 'index': block_index,
                         'lookupStatus':'FOUND', 'block': ir['blocks'][block_index]})
        if base['lookupStatus'] in ('MISSING_SNAPSHOT_PRECONDITION','STALE_SNAPSHOT'):
            base['safeToCompile'] = False
            base['errors'].append({'severity':'error','code':base['lookupStatus'],
                                   'message':'临时块索引要求匹配 outline 返回的文稿 SHA-256'})
    elif action == 'get':
        matches = [b for b in ir['blocks'] if b.get('id') == object_id]
        entries = [e for e in ir['objects']['entries'] if e['id'] == object_id]
        if len(matches) > 1 or len(entries) > 1:
            base.update({'ok':False,'safeToCompile':False, 'found':False,
                         'ambiguous':True,'lookupStatus':'AMBIGUOUS_ID','id':object_id})
            if not any(e['code']=='DUPLICATE_ID' for e in base['errors']):
                base['errors'].append({'severity':'error','code':'AMBIGUOUS_ID',
                                      'message':'对象 ID 不是唯一定位键：'+str(object_id)})
        elif len(matches) == 1 and len(entries) == 1:
            base.update({'found':True,'ambiguous':False,'lookupStatus':'FOUND',
                         'object':entries[0],'block':matches[0]})
        else:
            base.update({'found':False,'ambiguous':False,'lookupStatus':'NOT_FOUND','id':object_id})
    else:
        raise ValueError('Unsupported read action')
    return base


def analyze_file(file: Path, *, assets: Path | None = None) -> dict:
    path = file / 'report.md' if file.is_dir() else file
    raw = path.read_bytes()
    has_bom = raw.startswith(b'\xef\xbb\xbf')
    # Decode before adding a snapshot, never rewrite/normalize the raw bytes.
    ir = analyze(raw.decode('utf-8'), assets=assets)
    ir['source_snapshot'].update({
        'file_sha256': hashlib.sha256(raw).hexdigest(),
        'file_bytes': len(raw),
        'encoding': 'utf-8-sig' if has_bom else 'utf-8',
        'has_bom': has_bom,
    })
    return ir


def main(argv=None):
    for stream in (sys.stdout,sys.stderr):
        if hasattr(stream,'reconfigure'):stream.reconfigure(encoding='utf8')
    parser = argparse.ArgumentParser(description='Read-only object and reference inspection; stdout JSON only')
    parser.add_argument('action', choices=('summary','objects','references','diagnostics','get','outline','get-block','sections','get-section'))
    parser.add_argument('source', type=Path, help='UTF-8 report.md or containing project folder')
    parser.add_argument('--id', dest='object_id', help='Stable ID for get or get-section')
    parser.add_argument('--index', dest='block_index', type=int, help='Snapshot-scoped index; required with get-block')
    parser.add_argument('--expect-sha256', help='Snapshot text_utf8_sha256 required with --index or --section-index')
    parser.add_argument('--section', action='append', help='Exact heading title; repeat for a parent/child path')
    parser.add_argument('--section-index', type=int, help='Zero-based index from sections; requires --expect-sha256')
    parser.add_argument('--check-assets', action='store_true', help='Also verify referenced assets exist')
    args = parser.parse_args(argv)
    if args.action == 'get' and not args.object_id:parser.error('get requires --id')
    if args.action not in ('get', 'get-section') and args.object_id is not None:parser.error('--id requires get or get-section')
    if args.action == 'get-block' and args.block_index is None:parser.error('get-block requires --index')
    if args.action != 'get-block' and args.block_index is not None:parser.error('--index is only supported for get-block')
    if args.action not in ('get-block', 'get-section') and args.expect_sha256 is not None:
        parser.error('--expect-sha256 requires get-block or get-section')
    if args.action != 'get-section' and (args.section is not None or args.section_index is not None):
        parser.error('--section and --section-index require get-section')
    if args.expect_sha256 is not None and (len(args.expect_sha256)!=64 or any(c not in '0123456789abcdef' for c in args.expect_sha256)):
        parser.error('--expect-sha256 requires a lowercase SHA-256 digest')
    path = args.source / 'report.md' if args.source.is_dir() else args.source
    try:
        ir = analyze_file(path, assets=path.parent/'assets' if args.check_assets else None)
        result = project(ir, args.action, args.object_id, args.block_index, args.expect_sha256, args.section, args.section_index)
    except (OSError, UnicodeError, ValueError) as exc:
        result = {'schema': VERSION, 'ok': False, 'safeToCompile': False,
                  'errors': [{'severity':'error', 'code':'SOURCE_UNREADABLE', 'message':str(exc)}],
                  'warnings': []}
    print(json.dumps(result, ensure_ascii=False, separators=(',',':')))
    return 0 if result['ok'] and result.get('found',True) else 1


if __name__ == '__main__':raise SystemExit(main())
