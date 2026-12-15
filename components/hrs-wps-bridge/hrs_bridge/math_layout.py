"""Display-math width estimation and semantic line-breaking for Word export.

Operates purely on export views without rewriting source Markdown. Explicit
multi-line environments and manual `\\\\` breaks are left untouched; overlong
single-line formulas split only at depth-0 semantic boundaries.
"""
import re

_MULTILINE_ENV_RE = re.compile(
    r'\\begin\s*\{\s*(?:aligned|align\*?|gathered|gather\*?|split|'
    r'cases|dcases|rcases|eqnarray\*?|multline\*?|flalign\*?)\s*\}'
)

_SPACE_WIDTHS = {
    '\\,': 0.17, '\\:': 0.22, '\\;': 0.28, '\\ ': 0.33, '\\!': -0.17,
    '\\quad': 1.0, '\\qquad': 2.0, '\\enspace': 0.5, '\\thinspace': 0.17,
}
_ZERO_WIDTH_CMDS = frozenset({
    '\\big', '\\Big', '\\bigg', '\\Bigg',
    '\\bigl', '\\bigr', '\\Bigl', '\\Bigr', '\\biggl', '\\biggr', '\\Biggl', '\\Biggr',
    '\\displaystyle', '\\textstyle', '\\scriptstyle', '\\scriptscriptstyle', '\\limits', '\\nolimits',
})
_WRAPPER_CMDS = frozenset({
    '\\mathrm', '\\mathbf', '\\boldsymbol', '\\mathit', '\\mathcal', '\\mathbb', '\\mathfrak',
    '\\mathsf', '\\mathtt', '\\text', '\\textrm', '\\textbf', '\\textit', '\\operatorname',
    '\\bar', '\\hat', '\\tilde', '\\vec', '\\dot', '\\ddot', '\\overline', '\\underline',
    '\\widehat', '\\widetilde', '\\bm', '\\mbox',
})
_BIG_OPS = frozenset({
    '\\sum', '\\prod', '\\int', '\\oint', '\\iint', '\\iiint',
    '\\bigcup', '\\bigcap', '\\bigoplus', '\\bigotimes', '\\coprod',
})
_LIMIT_OPS = frozenset({
    '\\min', '\\max', '\\lim', '\\inf', '\\sup', '\\arg', '\\det',
    '\\sin', '\\cos', '\\tan', '\\exp', '\\log', '\\ln', '\\operatorname',
})
_ARROWS = frozenset({
    '\\Longrightarrow', '\\Longleftrightarrow', '\\implies', '\\iff',
    '\\Rightarrow', '\\Leftrightarrow', '\\longrightarrow', '\\longleftarrow',
})
_REL_CMDS = frozenset({
    '\\equiv', '\\approx', '\\simeq', '\\cong', '\\le', '\\leq', '\\ge', '\\geq',
    '\\propto', '\\sim', '\\ne', '\\neq', '\\ll', '\\gg', '\\subset', '\\subseteq', '\\in',
})
_BIN_CMDS = frozenset({'\\pm', '\\mp', '\\times', '\\cdot', '\\circ', '\\oplus', '\\otimes', '\\div'})

# Flat single-token command width lookup; structural commands handled explicitly.
_CMD_WIDTHS = {
    **_SPACE_WIDTHS,
    **dict.fromkeys(_ZERO_WIDTH_CMDS, 0.0),
    **dict.fromkeys(('\\left', '\\right'), 0.65),  # Stretchy OMML fence padding in Word/WPS.
    **dict.fromkeys(_ARROWS, 1.85),
    **dict.fromkeys(_REL_CMDS, 1.15),
    **dict.fromkeys(_BIN_CMDS, 0.95),
    **dict.fromkeys(('\\|', '\\Vert', '\\lVert', '\\rVert'), 0.6),
    **dict.fromkeys(('\\{', '\\}', '\\lvert', '\\rvert', '\\langle', '\\rangle',
                     '\\lfloor', '\\rfloor', '\\lceil', '\\rceil'), 0.45),
    **dict.fromkeys(('\\dots', '\\cdots', '\\ldots'), 1.25),
}
_TRIM_SPACES = ('\\qquad', '\\quad', '\\;', '\\:', '\\,', '\\ ')
_BREAK_PRIORITY_PENALTY = {0: 0, 1: 0, 2: 2, 3: 5, 4: 18, 5: 60}
_MACRO_DEF_CMDS = frozenset({'\\def', '\\let', '\\newcommand', '\\renewcommand'})
_SCOPED_STYLE_CMDS = frozenset({
    '\\rm', '\\bf', '\\it', '\\sf', '\\tt', '\\cal',
    '\\displaystyle', '\\textstyle', '\\scriptstyle', '\\scriptscriptstyle', '\\color',
})


def _has_unsafe_split_syntax(tex):
    """Reject comments, macro definitions, and unbraced depth-0 style switches."""
    i, n, brace_d = 0, len(tex), 0
    while i < n:
        ch = tex[i]
        if ch == '%':
            return True
        if ch == '\\':
            cmd, next_i = _scan_cmd(tex, i)
            if cmd in _MACRO_DEF_CMDS or (brace_d == 0 and cmd in _SCOPED_STYLE_CMDS):
                return True
            i = next_i
            continue
        if ch == '{':
            brace_d += 1
        elif ch == '}':
            brace_d = max(0, brace_d - 1)
        i += 1
    return False


def _scan_cmd(tex, pos):
    """Scan one backslash command starting at `pos`; return `(cmd, next_pos)`."""
    n = len(tex)
    j = pos + 1
    if j < n and tex[j].isalpha():
        while j < n and tex[j].isalpha():
            j += 1
    elif j < n:
        j += 1
    return tex[pos:j], j


def _read_group(tex, pos):
    """Read one braced `{...}` group or single token starting at `pos`."""
    n = len(tex)
    while pos < n and tex[pos].isspace():
        pos += 1
    if pos >= n:
        return '', pos
    if tex[pos] == '{':
        depth = 1
        i = pos + 1
        while i < n and depth > 0:
            if tex[i] == '\\' and i + 1 < n:
                i += 2
                continue
            depth += (tex[i] == '{') - (tex[i] == '}')
            i += 1
        return tex[pos + 1:i - 1], i
    if tex[pos] == '\\' and pos + 1 < n:
        return _scan_cmd(tex, pos)
    return tex[pos], pos + 1


def estimate_tex_em(tex):
    """Estimate rendered horizontal width of a display-math LaTeX fragment in em."""
    width = 0.0
    i, n = 0, len(tex)
    after_big_op = False
    while i < n:
        ch = tex[i]
        if ch.isspace():
            i += 1
            continue
        if ch in '_^':
            scripts = []
            while i < n and tex[i] in '_^':
                arg, i = _read_group(tex, i + 1)
                scripts.append(estimate_tex_em(arg))
                while i < n and tex[i].isspace():
                    i += 1
            span = max(scripts, default=0.0)
            width += max(0.0, span * 0.72 - 1.3) if after_big_op else span * 0.68
            after_big_op = False
            continue
        after_big_op = False
        if ch == '{':
            arg, i = _read_group(tex, i)
            width += estimate_tex_em(arg)
            continue
        if ch == '}':
            i += 1
            continue
        if ch == '\\' and i + 1 < n:
            cmd, i = _scan_cmd(tex, i)
            if cmd in _CMD_WIDTHS:
                width += _CMD_WIDTHS[cmd]
            elif cmd in ('\\frac', '\\dfrac'):
                num, i = _read_group(tex, i)
                den, i = _read_group(tex, i)
                width += max(estimate_tex_em(num), estimate_tex_em(den)) + 0.45
            elif cmd == '\\tfrac':
                # Pandoc emits linear slashed fractions for \tfrac in OMML.
                num, i = _read_group(tex, i)
                den, i = _read_group(tex, i)
                width += (estimate_tex_em(num) + estimate_tex_em(den)) * 0.85 + 0.75
            elif cmd == '\\sqrt':
                if i < n and tex[i] == '[':
                    end_opt = tex.find(']', i + 1)
                    if end_opt != -1:
                        i = end_opt + 1
                body, i = _read_group(tex, i)
                width += estimate_tex_em(body) + 0.9
            elif cmd in ('\\underbrace', '\\overbrace', '\\underset', '\\overset'):
                first, i = _read_group(tex, i)
                first_w = estimate_tex_em(first)
                while i < n and tex[i].isspace():
                    i += 1
                if cmd in ('\\underbrace', '\\overbrace'):
                    note_w = 0.0
                    if i < n and tex[i] in '_^':
                        note, i = _read_group(tex, i + 1)
                        note_w = estimate_tex_em(note) * 0.72
                    width += max(first_w, note_w)
                else:
                    second, i = _read_group(tex, i)
                    width += max(estimate_tex_em(second), first_w * 0.72)
            elif cmd in _WRAPPER_CMDS:
                if cmd == '\\operatorname' and i < n and tex[i] == '*':
                    i += 1
                body, i = _read_group(tex, i)
                width += estimate_tex_em(body) + (0.2 if cmd == '\\operatorname' else 0.0)
            elif cmd in _BIG_OPS:
                width += 1.45
                after_big_op = True
            elif cmd in _LIMIT_OPS:
                width += len(cmd) * 0.56 - 0.31
                after_big_op = True
            else:
                width += 0.68
            continue
        if ch in '=<>':
            width += 1.15
        elif ch in '+-':
            width += 0.95
        elif ch in '()[]|':
            width += 0.42
        elif ch in ',;:':
            width += 0.45
        else:
            width += 1.0 if ord(ch) > 0x2E80 else 0.58
        i += 1
    return width


def _trim_left_space_cmds(tex, pos):
    """Trim trailing whitespace and decorative TeX spacing before a break."""
    while pos > 0:
        if tex[pos - 1].isspace():
            pos -= 1
            continue
        for sp in _TRIM_SPACES:
            if tex.endswith(sp, 0, pos):
                pos -= len(sp)
                break
        else:
            break
    return pos


def _find_top_level_breaks(tex):
    """Find depth-0 semantic break points as `(left_end, right_start, priority)`."""
    breaks = []
    i, n = 0, len(tex)
    brace_d = delim_d = env_d = paren_d = 0
    seen_rel = False
    after_op = True

    def add_before(pos, priority):
        left_end = _trim_left_space_cmds(tex, pos)
        if left_end > 0 and tex[left_end - 1] not in '_^':
            breaks.append((left_end, pos, priority))

    while i < n:
        ch = tex[i]
        if ch.isspace():
            i += 1
            continue
        if ch == '{':
            brace_d += 1
            i += 1
            continue
        if ch == '}':
            brace_d = max(0, brace_d - 1)
            after_op = False
            i += 1
            continue
        if ch == '\\' and i + 1 < n:
            cmd, j = _scan_cmd(tex, i)
            if cmd in ('\\begin', '\\end'):
                _, j = _read_group(tex, j)
                env_d = env_d + 1 if cmd == '\\begin' else max(0, env_d - 1)
                after_op = (cmd == '\\begin')
            elif cmd in ('\\left', '\\right'):
                _, j = _read_group(tex, j)
                delim_d = delim_d + 1 if cmd == '\\left' else max(0, delim_d - 1)
                after_op = (cmd == '\\left')
            elif brace_d == delim_d == env_d == paren_d == 0:
                if cmd in _ARROWS:
                    add_before(i, 2)
                    seen_rel, after_op = False, True
                elif cmd in _REL_CMDS:
                    add_before(i, 3 if seen_rel else 5)
                    seen_rel, after_op = True, True
                elif cmd in ('\\pm', '\\mp') and not after_op:
                    add_before(i, 4)
                    after_op = True
                elif cmd not in _SPACE_WIDTHS and cmd not in _ZERO_WIDTH_CMDS:
                    after_op = False
            else:
                after_op = False
            i = j
            continue
        if brace_d == delim_d == env_d == 0 and ch in '()[]':
            if ch in '([':
                paren_d += 1
                after_op = True
            else:
                paren_d = max(0, paren_d - 1)
                after_op = False
            i += 1
            continue
        if brace_d == delim_d == env_d == paren_d == 0:
            if ch in ',;':
                k = i + 1
                while k < n and tex[k].isspace():
                    k += 1
                for sp in ('\\qquad', '\\quad'):
                    if tex.startswith(sp, k) and not tex[k + len(sp):k + len(sp) + 1].isalpha():
                        right = k + len(sp)
                        while right < n and tex[right].isspace():
                            right += 1
                        if right < n:
                            breaks.append((i + 1, right, 1))
                            seen_rel, after_op = False, True
                            i = right
                            break
                else:
                    after_op = False
                    i += 1
                continue
            if ch in '=<>':
                add_before(i, 3 if seen_rel else 5)
                seen_rel, after_op = True, True
                i += 1
                continue
            if ch in '+-' and not after_op:
                add_before(i, 4)
                after_op = True
                i += 1
                continue
        after_op = False
        i += 1
    return [] if brace_d or delim_d or env_d or paren_d else breaks


def split_display_math(tex, max_em=26.8):
    """Split an overlong single-line display equation into balanced semantic lines."""
    raw = tex.strip()
    if not raw or _MULTILINE_ENV_RE.search(raw) or '\\\\' in raw:
        return [raw]
    # Comments run to the physical line end, and macro definitions or unbraced
    # depth-0 style declarations span across cuts. Braced groups such as
    # `{\rm eff}` or `{\displaystyle ...}` remain locally scoped and safe.
    if _has_unsafe_split_syntax(raw):
        return [raw]
    try:
        total = estimate_tex_em(raw)
    except RecursionError:
        return [raw]
    if total <= max_em:
        return [raw]
    breaks = _find_top_level_breaks(raw)
    if not breaks:
        return [raw]

    m = len(breaks)
    starts = [0] + [b[1] for b in breaks]
    ends = [b[0] for b in breaks] + [len(raw)]
    prios = [0] + [b[2] for b in breaks]
    # Each legal cut is at depth zero. Measure the atoms and any spacing
    # discarded at a cut once, never every overlapping substring.
    before, after = [], []
    width = 0.0
    for i, (start, end) in enumerate(zip(starts, ends)):
        atom = raw[start:end].strip()
        if not atom or atom.endswith(('^', '_', '\\')):
            return [raw]
        before.append(width)
        width += estimate_tex_em(atom)
        after.append(width)
        if i < m:
            width += estimate_tex_em(raw[end:starts[i + 1]])
        if width - before[-1] < 0.1:
            return [raw]

    inf = (10**9, 10**9, 10**9, 10**9)
    dp = [inf] * (m + 2)
    parent = [-1] * (m + 2)
    dp[0] = (0.0, 0, 0, 0.0)
    min_lines = max(2, int((total + max_em - 1e-6) // max_em) + (1 if total > max_em else 0))
    target = min(max_em * 0.78, total / min_lines)

    for v in range(1, m + 2):
        for u in range(v - 1, -1, -1):
            w = after[v - 1] - before[u]
            # Longer candidates cannot fit. Keep a single indivisible atom
            # even when it must exceed the target column width.
            if w > max_em and u < v - 1:
                break
            if dp[u] == inf:
                continue
            if w <= 0.1:
                continue
            over = max(0.0, w - max_em)
            orphan = 8.0 if (w < 3.5 and v < m + 1) else 0.0
            cand = (
                round(dp[u][0] + over * 100.0, 3),
                dp[u][1] + 1,
                dp[u][2] + (_BREAK_PRIORITY_PENALTY[prios[u]] if u > 0 else 0),
                round(dp[u][3] + ((w - target) ** 2) * 0.08 + orphan, 3),
            )
            if cand < dp[v]:
                dp[v] = cand
                parent[v] = u

    lines = []
    cur = m + 1
    while cur > 0:
        prev = parent[cur]
        if prev < 0:
            return [raw]
        lines.append(raw[starts[prev]:ends[cur - 1]].strip())
        cur = prev
    lines.reverse()
    return lines if len(lines) >= 2 else [raw]
