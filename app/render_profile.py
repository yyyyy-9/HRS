"""Shared output policy over the existing IR; source saving remains independent."""
import json
import re
from pathlib import Path
from product_settings import PROFILES,OPTIONS


def normalize(value=None):
    if value is None:return PROFILES['default']
    if value not in tuple(item['id'] for item in PROFILES['choices']):raise ValueError('未知渲染模式 / render profile')
    return value


def read(folder, default=None):
    if folder is None:return normalize(default)
    path=Path(folder)/'meta.json'
    if path.is_symlink():raise ValueError('工程模式配置不能是链接文件')
    if not path.is_file():return normalize(default)
    data=json.loads(path.read_text(encoding='utf-8-sig'))
    return normalize(data.get('render_profile',default))


def normalize_options(value=None):
    if value is None:value={}
    if not isinstance(value,dict):raise ValueError('渲染选项必须是对象')
    result={}
    for name,entry in OPTIONS.items():
        setting=value.get(name,entry['default'])
        if type(setting) is not bool:raise ValueError(entry['label']+'显示选项必须为布尔值')
        result[name]=setting
    return result


def new_options(profile=None):
    free=normalize(profile)=='free'
    return {name:entry['new_free'] if free else entry['default'] for name,entry in OPTIONS.items()}


def read_options(folder):
    if folder is None:return normalize_options()
    path=Path(folder)/'meta.json'
    if path.is_symlink():raise ValueError('工程显示配置不能是链接文件')
    if not path.is_file():return normalize_options()
    return normalize_options(json.loads(path.read_text(encoding='utf-8-sig')).get('render_options'))


_NUMBER = re.compile(r'(?P<path>[0-9]+(?:\.[0-9]+)*)(?P<mark>[.)、]?)[ \t]+')
# A unit rules out numbering. An unfamiliar unit is never evidence *for* it.
_UNIT = re.compile(
    r'(?:[kMGTcmnuµμpfa]?(?:m|s|g|Hz|rad|Pa|J|W|V|A|K|N|F|H|T|L|Ω|Ω|mol|eV)'
    r'|rpm|r/min|r/s|dBm?|dBc|ppm|ppb|px|Å|min|h|lines/mm|lp/mm|grooves/mm)(?![a-zA-Z])'
    r'|[%‰°℃℉]|(?:纳米|微米|毫米|厘米|千米|毫秒|秒钟|转/分|摄氏度)'
)


def _chapter_prefixes(headings):
    """Keep ambiguous numbers as notices. Offer edits only for delimiters or confirmed outlines."""
    candidates = {}
    confirmed = set()
    parents = {}
    for i, heading in enumerate(headings):
        level = heading['level']
        for depth in range(level, 7):
            parents.pop(depth, None)
        if level == 1:
            continue
        text = heading.get('text','').strip()
        if text.startswith('**') and text.endswith('**') and '**' not in text[2:-2]:
            text = text[2:-2].strip()
        number = _NUMBER.match(text)
        if not number:
            continue
        rest = text[number.end():]
        if not number['mark'] and _UNIT.match(rest.lstrip('*_`')):
            continue
        candidates[i] = number[0]
        if not rest or not heading.get('source','').lstrip(' ').startswith('#'):
            continue
        path = number['path'].split('.')
        if number['mark']:
            confirmed.add(i)
        if len(path) > 6 or any(part.startswith('0') or len(part) > 3 for part in path):
            continue
        parent = parents.get(level - 1)
        if parent and path[:-1] == parent[1]:
            confirmed.update((parent[0], i))
        parents[level] = (i, path)
    return {i: prefix if i in confirmed else None for i, prefix in candidates.items()}


def output_checks(ir,profile='engineering'):
    """Read heading records already parsed by report_contract, never reparse text."""
    if normalize(profile)!='engineering':return []
    result=[];previous=0;main_count=0
    headings = [h for h in ir.get('blocks',[]) if h.get('type') == 'heading']
    prefixes = _chapter_prefixes(headings)
    for i, heading in enumerate(headings):
        level=heading['level']
        def add(code,severity,message,**details):
            result.append({'code':code,'severity':severity,'message':message,**details,
                **{key:heading[key] for key in ('line','start','end') if key in heading}})
        if level==1:
            main_count+=1
            if main_count>1:add('MULTIPLE_H1','error','工程报告只能有一个主标题；请将本处改为正文章节标题')
        if previous and level>previous+1:add('HEADING_LEVEL_GAP','error','章节标题向下跳级；请补齐标题层级')
        if i in prefixes:
            if prefixes[i]:
                add('HEADING_SOURCE_PREFIX','warning','标题含手工章号，输出会自动编号，请核对',heading_prefix=prefixes[i])
            else:
                add('HEADING_SOURCE_PREFIX','warning','标题开头的数字可能是手工章号，请核对。此处保留原文')
        previous=level
    # The actionable prefix notice must be visible before long core diagnostic lists.
    return sorted(result,key=lambda d:(d['code']!='HEADING_SOURCE_PREFIX',d.get('line',0)))


def require_output(ir,profile='engineering',accept_numbered_headings=False):
    diagnostics=output_checks(ir,profile)
    errors=[d for d in diagnostics if d['severity']=='error']
    if errors:raise ValueError('工程输出检查失败：'+errors[0]['code']+'：'+errors[0]['message'])
    if any(d['code']=='HEADING_SOURCE_PREFIX' for d in diagnostics) and not accept_numbered_headings:
        raise ValueError('HEADING_SOURCE_PREFIX：请核对手工章号；程序调用须显式接受本次源快照的提醒')
    return diagnostics
