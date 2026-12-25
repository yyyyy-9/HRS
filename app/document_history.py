"""Read-only saved-source comparisons, scoped to the active document."""
from difflib import SequenceMatcher
import re

from file_io import digest
from project_commit import read_backup, report_backups
from project_workspace import is_link

LIMIT = 10 * 1024 * 1024
_FENCE_RE = re.compile(r'^ {0,3}(`{3,}|~{3,})')
_HEADING_RE = re.compile(r'^ {0,3}(#{1,6})[ \t]+(.+?)\s*$')
_ANCHOR_TAIL_RE = re.compile(r'[ \t]+\{#sec-[A-Za-z0-9_-]{1,60}\}$')


def _heading_context(lines):
    """Map each 0-based line index to its enclosing ATX heading, skipping fenced code."""
    result = [''] * len(lines)
    current, fence_char, fence_len = '', '', 0
    for idx, line in enumerate(lines):
        fence = _FENCE_RE.match(line)
        if fence:
            marker = fence.group(1)
            if not fence_char:
                fence_char, fence_len = marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len and not line[fence.end():].strip():
                fence_char, fence_len = '', 0
        elif not fence_char:
            heading = _HEADING_RE.match(line)
            if heading:
                title = _ANCHOR_TAIL_RE.sub('', heading.group(2).rstrip('#').rstrip()).strip()
                if title:
                    current = (heading.group(1) + ' ' + title)[:80]
        result[idx] = current
    return result


def _disk(path):
    if path is None or is_link(path) or not path.is_file():
        raise ValueError('正式稿已移动或无法读取')
    with path.open('rb') as stream:
        raw = stream.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError('正式稿超过 10 MiB，请在外部核对')
    return raw


def _diff(saved, current, *, context=0):
    """Compare lines without rewriting line endings or unbounded HTML output."""
    if saved == current:
        return dict(rows=[], added=0, removed=0, clipped=False, coarse=False)
    if any(text.count('\n') + text.count('\r') > 500_000 for text in (saved, current)):
        raise ValueError('文稿行数过多，请在外部核对差异')
    a, b = saved.splitlines(), current.splitlines()
    rows, added, removed, clipped = [], 0, 0, False
    # Skip matching margins before matching the interior of a long manuscript.
    start, left, right = 0, len(a), len(b)
    while start < min(left, right) and a[start] == b[start]:
        start += 1
    while min(left, right) > start and a[left-1] == b[right-1]:
        left -= 1
        right -= 1
    if (left-start)*(right-start) > 16_000_000:
        ops = [('replace', 0, left-start, 0, right-start)]
        coarse = True
    else:
        ops = SequenceMatcher(None, a[start:left], b[start:right]).get_opcodes()
        coarse = False

    def push(mark, number, text):
        nonlocal clipped
        if len(rows) >= 400:
            clipped = True
            return False
        clipped |= len(text) > 1200
        rows.append([mark, number, text[:1200] + ('…' if len(text) > 1200 else '')])
        return True

    if context <= 0:
        for kind, i, j, k, l in ops:
            if kind == 'equal':
                continue
            removed += j-i
            added += l-k
            for mark, lines, first, last in (('-', a, i, j), ('+', b, k, l)):
                for n in range(first+start, last+start):
                    if not push(mark, n+1, lines[n]):
                        break
        return dict(rows=rows, added=added, removed=removed, clipped=clipped, coarse=coarse)

    changes = []
    for kind, i, j, k, l in ops:
        if kind == 'equal':
            continue
        removed += j-i
        added += l-k
        changes.append((i+start, j+start, k+start, l+start))
    if not changes:
        return dict(rows=rows, added=added, removed=removed, clipped=clipped, coarse=coarse)

    groups = [[changes[0]]]
    for op in changes[1:]:
        prev = groups[-1][-1]
        if op[0] - prev[1] <= 2 * context and op[2] - prev[3] <= 2 * context:
            groups[-1].append(op)
        else:
            groups.append([op])

    headings = _heading_context(b)
    removed_targets = {}
    for group in groups:
        a0, _, b0, _ = group[0]
        _, a1, _, b1 = group[-1]
        pre = min(context, a0, b0)
        post = min(context, len(a) - a1, len(b) - b1)
        anchor = min(max(1, b0 + 1), max(1, len(b)))
        heading = headings[anchor - 1] if headings else ''
        label = f'{heading} · 第 {anchor} 行' if heading else f'第 {anchor} 行'
        if not push('@', anchor, label):
            break
        for idx in range(b0 - pre, b0):
            if not push(' ', idx + 1, b[idx]):
                break
        prev_b = b0
        for op_a0, op_a1, op_b0, op_b1 in group:
            for idx in range(prev_b, op_b0):
                if not push(' ', idx + 1, b[idx]):
                    break
            for idx in range(op_a0, op_a1):
                if not push('-', idx + 1, a[idx]):
                    break
                # Pair replacements by offset within this edit. For deletions
                # use the next surviving line, or the last line at EOF.
                if op_b1 > op_b0:
                    target = min(op_b0 + idx - op_a0 + 1, op_b1)
                else:
                    target = min(op_b0 + 1, max(1, len(b)))
                removed_targets[idx + 1] = target
            for idx in range(op_b0, op_b1):
                if not push('+', idx + 1, b[idx]):
                    break
            prev_b = op_b1
        for idx in range(b1, b1 + post):
            if not push(' ', idx + 1, b[idx]):
                break
    return dict(rows=rows, added=added, removed=removed, clipped=clipped, coarse=coarse,
                removed_targets=removed_targets)


def inspect_document(server, doc_id, request):
    folder = server.project_path(doc_id)
    if folder is None:
        raise ValueError('请先保存文稿')
    try:
        raw = _disk(server.source_path(doc_id))
        reply = {'ok': True, 'revision': digest(raw)}
        action = request.get('action')
        if action == 'revision':
            return reply
        if action == 'list':
            reply['items'] = [{'id': path.name, 'time': stamp.isoformat(timespec='seconds')}
                              for path, stamp in report_backups(folder)[:30]]
            return reply
        if action not in ('compare', 'read'):
            raise ValueError('未知版本操作')
        selected = request.get('version')
        if selected != 'disk':
            path = next((p for p, _ in report_backups(folder)[:30] if p.name == selected), None)
            if path is None:
                raise ValueError('该备份已不可用，请重新查看')
            raw = read_backup(path)
        reply['sha256'] = digest(raw)
        text = raw.decode('utf-8-sig')
        if action == 'read':
            if request.get('sha256') != reply['sha256']:
                raise ValueError('所选版本已变化，请重新比较')
            reply['markdown'] = text
        else:
            current = request.get('markdown')
            if not isinstance(current, str) or len(current.encode('utf8')) > LIMIT:
                raise ValueError('当前稿无效或超过 10 MiB')
            context = request.get('context', 0)
            if not isinstance(context, int) or isinstance(context, bool) or context < 0 or context > 5:
                raise ValueError('无效的对照上下文行数')
            reply.update(_diff(text, current, context=context), identical=text == current)
        return reply
    except UnicodeDecodeError as error:
        raise ValueError('所选版本不是有效的 UTF-8 文稿') from error
    except OSError as error:
        raise ValueError('暂时无法读取文稿或备份，请稍后重试') from error
