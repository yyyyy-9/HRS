"""Read-only saved-source comparisons, scoped to the active document."""
from difflib import SequenceMatcher

from file_io import digest
from project_commit import read_backup, report_backups
from project_workspace import is_link

LIMIT = 10 * 1024 * 1024


def _disk(path):
    if path is None or is_link(path) or not path.is_file():
        raise ValueError('正式稿已移动或无法读取')
    with path.open('rb') as stream:
        raw = stream.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError('正式稿超过 10 MiB，请在外部核对')
    return raw


def _diff(saved, current):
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
    for kind, i, j, k, l in ops:
        if kind == 'equal':
            continue
        removed += j-i
        added += l-k
        for mark, lines, first, last in (('-', a, i, j), ('+', b, k, l)):
            for n in range(first+start, last+start):
                if len(rows) >= 400:
                    clipped = True
                    break
                text = lines[n]
                clipped |= len(text) > 1200
                rows.append([mark, n+1, text[:1200] + ('…' if len(text)>1200 else '')])
    return dict(rows=rows, added=added, removed=removed, clipped=clipped, coarse=coarse)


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
            reply.update(_diff(text, current), identical=text == current)
        return reply
    except UnicodeDecodeError as error:
        raise ValueError('所选版本不是有效的 UTF-8 文稿') from error
    except OSError as error:
        raise ValueError('暂时无法读取文稿或备份，请稍后重试') from error
