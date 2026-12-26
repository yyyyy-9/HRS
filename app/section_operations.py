"""Section selectors over authoritative report_contract IR; offsets remain UTF-16."""
from __future__ import annotations
import re

class SectionLookupError(ValueError):
    """One lookup contract for read, plan and replay. No source in candidates."""
    def __init__(self, code, message, candidates=()):
        super().__init__(f'{code}: {message}')
        self.code = code
        self.message = message
        self.candidates = candidates

def sections(ir):
    blocks = ir['blocks']
    stack = []
    result = []
    document_end = ir['source_snapshot']['utf16_length']
    for block in blocks:
        if block['type'] != 'heading':
            continue
        while stack and stack[-1]['level'] >= block['level']:
            stack.pop()['end'] = block['start']
        parent_path = stack[-1]['path'] if stack else []
        item = {**block, 'index': len(result), 'path': [*parent_path, block['text']],
                'bodyStart': block['end'], 'end': document_end}
        stack.append(item)
        result.append(item)
    # Blank lines cannot end an unclosed raw HTML block. Appending after it
    # would hide the new prose; inserting before it preserves the author's bytes.
    if blocks and blocks[-1].get('missingHtmlClose'):
        for item in stack:
            item['appendAt'] = blocks[-1]['start']
    return result

def locate(ir, path=None, *, section_id=None, section_index=None, expected_sha256=None):
    """Resolve a path suffix, globally unique heading ID or snapshot section ordinal."""
    if sum(value is not None for value in (path, section_id, section_index)) != 1:
        raise SectionLookupError('INVALID_SECTION_SELECTOR', '请只指定标题路径、章节 ID 或章节序号中的一种')
    if section_index is not None:
        if type(section_index) is not int or section_index < 0:
            raise SectionLookupError('INVALID_SECTION_INDEX', '章节序号必须为非负整数')
        if expected_sha256 is None:
            raise SectionLookupError('MISSING_SNAPSHOT_PRECONDITION', '章节序号须同时指定文稿快照 SHA-256')
    if expected_sha256 is not None and expected_sha256 != ir['source_snapshot']['text_utf8_sha256']:
        raise SectionLookupError('STALE_SNAPSHOT', '文稿已变化，请重新读取章节目录')
    if section_index is not None:
        items = sections(ir)
        if section_index < len(items):
            return items[section_index]
        raise SectionLookupError('MISSING_SECTION', '该快照中没有此章节序号')
    if section_id is not None:
        if not isinstance(section_id, str) or not section_id.strip():
            raise SectionLookupError('INVALID_SECTION_SELECTOR', '章节 ID 必须为非空字符串')
        if sum(b.get('id') == section_id for b in ir['blocks']) > 1:
            raise SectionLookupError('AMBIGUOUS_ID', '章节 ID 不唯一，请检查重号')
        found = [item for item in sections(ir) if item.get('id') == section_id]
    else:
        if not isinstance(path, list) or not path or any(not isinstance(t, str) or not t.strip() for t in path):
            raise SectionLookupError('INVALID_SECTION_PATH', '章节路径必须为非空标题数组')
        found = [item for item in sections(ir) if item['path'][-len(path):] == path]
    if not found:
        raise SectionLookupError('MISSING_SECTION', '未找到对应章节')
    if len(found) > 1:
        raise SectionLookupError('AMBIGUOUS_SECTION', '标题路径不唯一，请用完整路径、章节 ID 或快照章节序号', found)
    return found[0]

def edit(text,item,replacement,operation):
    newline='\r\n' if '\r\n' in text else '\n'
    replacement=re.sub(r'\r\n?|\n',lambda _:newline,replacement)
    a,b=item['bodyStart'],item['end']
    if operation=='append':a=b=item.get('appendAt',b)
    elif operation=='prepend':b=a
    elif operation!='replace-body':raise ValueError('Section operation must be append, prepend or replace-body')
    raw=text.encode('utf-16-le');left=raw[:a*2].decode('utf-16-le');right=raw[b*2:].decode('utf-16-le')
    leading='' if not replacement or not left or left.endswith(newline*2) else newline if left.endswith(newline) else newline*2
    trailing='' if not right or not replacement or replacement.endswith(newline*2) else newline if replacement.endswith(newline) else newline*2
    return a,b,leading+replacement+trailing
