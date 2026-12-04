"""Read-only GFM pipe table recognizer for engineering-report-ir-v1.

Shares the same conservative source semantics as web/pipe_tables.js:
no migration of Markdown, no invented stable id, no HTML execution. A full
Markdown parser is still required for the eventual Word inline-style AST.
"""
import re

from reference_context import is_escaped as _escaped

DELIMITER=re.compile(r'^:?-{3,}:?$')
CAPTION=re.compile(r'^ {0,3}:[ \t]+([^\r\n]*?)(?:[ \t]+\{#(tbl-[A-Za-z0-9_-]{1,60})\})?[ \t]*$')
MAX_ROWS,MAX_COLS=100,30


def _math_end(text,start):
    """Bounded cell math, matching TableContent.tokenize(table=True).

    Only complete delimiters protect pipes. Dollar flanking rejects currency
    across cells; backslash parity and code spans remain owned by split_cells.
    """
    opener=next((v for v in ('$$','$',r'\(',r'\[') if text.startswith(v,start)),None)
    if not opener:return None
    if _escaped(text,start):return None
    if opener=='$' and (start+1==len(text) or text[start+1].isspace()):return None
    closer={r'\(':r'\)',r'\[':r'\]'}.get(opener,opener)
    pos=start+len(opener)
    while True:
        end=text.find(closer,pos)
        if end<0:return None
        if _escaped(text,end) or (closer=='$' and (text[end-1:end]=='$' or text[end+1:end+2]=='$' or text[end-1:end].isspace())):
            pos=end+len(closer);continue
        return end+len(closer) if text[start+len(opener):end].strip() else None


def split_cells(value, *, spans=None):
    """Split a GFM row. Escape parity is identical to web/pipe_tables.js.

    Odd runs before | escape the pipe; even runs leave it a separator.
    Backslash pairs immediately before a pipe decode to literal slashes.
    Backticks protect pipes from being treated as cell boundaries. If supplied,
    spans receives untrimmed source offsets for each cell, including overflow.
    """
    text=value.strip()
    offset=len(value)-len(value.lstrip()) if spans is not None else 0
    if text.startswith('|'):text=text[1:];offset+=1
    if text.endswith('|'):
        if not _escaped(text,len(text)-1):text=text[:-1]
    cells=[];buffer=[];fence=0;i=0;start=0
    while i<len(text):
        ch=text[i]
        if not fence and (ch=='$' or text.startswith((r'\(',r'\['),i)):
            end=_math_end(text,i)
            if end is not None:
                buffer.append(re.sub(r'(\\+)\|',lambda m:'\\'*(len(m[1])//2)+'|',text[i:end]));i=end;continue
        if ch=='\\':
            j=i+1
            while j<len(text) and text[j]=='\\':j+=1
            n=j-i
            if j<len(text) and text[j]=='|' and not fence:
                buffer.append('\\'*(n//2))
                if n%2:buffer.append('|');i=j+1;continue
                i=j;continue
            buffer.append('\\'*n);i=j;continue
        if ch=='`':
            n=1
            while i+n<len(text) and text[i+n]=='`':n+=1
            if fence==0:fence=n
            elif fence==n:fence=0
            buffer.append(text[i:i+n]);i+=n;continue
        if ch=='|' and not fence:
            if spans is not None:spans.append((offset+start,offset+i))
            start=i+1
            cells.append(''.join(buffer).strip());buffer=[]
        else:buffer.append(ch)
        i+=1
    if spans is not None:spans.append((offset+start,offset+len(text)))
    cells.append(''.join(buffer).strip())
    return cells


def parse_caption(line):
    hit=CAPTION.fullmatch(line)
    if not hit:return None
    caption=hit[1].strip();stable_id=hit[2]
    identity=re.fullmatch(r'\{#(tbl-[A-Za-z0-9_-]{1,60})\}',caption)
    if identity:caption='';stable_id=identity[1]
    if (not caption and not stable_id) or len(caption)>300:raise ValueError('GFM 表题应为 1–300 个字')
    return caption,stable_id


def parse_at(lines,index):
    """Return the table block at index or None. Adjacent caption is preferred.

    A standalone pipe table is treated as ordinary body structure even without
    a Quarto caption. An ID is only registered if explicitly authored.
    """
    if index+1>=len(lines):return None
    second=lines[index+1].rstrip('\r\n')
    if '---' not in second:return None
    first=lines[index].rstrip('\r\n')
    if index==0:first=first.lstrip('\ufeff')
    if re.match(r'^ {4}|^\t|^\s*>',first) or re.match(r'^ {4}|^\t|^\s*>',second):return None
    if not ('|' in first and '|' in second):return None
    header=split_cells(first);delimiter=split_cells(second)
    if not (1<=len(header)<=MAX_COLS and len(header)==len(delimiter) and
            all(DELIMITER.fullmatch(cell) for cell in delimiter)):
        return None
    align=['center' if v.startswith(':') and v.endswith(':') else 'right' if v.endswith(':') else 'left' if v.startswith(':') else None for v in delimiter]
    rows=[header];end=index+2
    while end<len(lines):
        line=lines[end].rstrip('\r\n')
        if not line.strip():break
        if CAPTION.fullmatch(line):break
        if re.match(r'^ {4}|^\t|^\s*>|^ {0,3}(?:#{1,6}(?:[ \t]|$)|[`~]{3,}|:::[ \t]*)',line):break
        if '|' not in line:break  # adjacent prose is not another table row
        cells=split_cells(line)
        # GFM pads short data rows and ignores excess data cells for display.
        if len(cells)<len(header):cells.extend(['']*(len(header)-len(cells)))
        cells=cells[:len(header)]
        if len(rows)>=MAX_ROWS:raise ValueError('Markdown 管道表格不能超过 100 行（含表头）')
        if any(len(c)>30000 for c in cells):raise ValueError('Markdown 管道表格单格内容过长')
        rows.append(cells);end+=1
    caption='';stable_id=None
    # Adjacent caption is the canonical authoring form. One empty line is
    # accepted strictly for older documents; two blanks are not associated.
    cap_idx=end
    if cap_idx<len(lines) and not lines[cap_idx].strip():cap_idx+=1
    if cap_idx<len(lines):
        parsed=parse_caption(lines[cap_idx].rstrip('\r\n'))
        if parsed:
            caption,stable_id=parsed
            end=cap_idx+1
    source=''.join(lines[index:end])
    return {'source':source,'lines':end-index,'sourceKind':'gfm-pipe','id':stable_id,
            'data':{'schema':'gfm-pipe-table-v1','sourceKind':'gfm-pipe','id':stable_id,'caption':caption,
                    'header':header,'align':align,'rows':rows,'source':source}}
