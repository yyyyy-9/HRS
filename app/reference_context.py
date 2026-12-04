"""Mask non-prose Markdown contexts without changing length or line endings.

This is a bounded context scanner for report references, not a Markdown renderer.
Link labels remain prose; destinations/titles, images, code, math, definitions and
HTML syntax do not. Original indices are retained for UTF-16 range conversion.
"""
from __future__ import annotations

import re

DEFINITION = re.compile(r'^ {0,3}\[(?!\^)([^\]\r\n]+)\]:[ \t]*([^\r\n]*)(?:\r?\n|$)', re.M)
FOOTNOTE_DEF_PREFIX = re.compile(r'^ {0,3}\[\^[^\]\r\n]+\]:', re.M)
BACKTICKS = re.compile(r'`+')
INLINE_TAG = re.compile(
    r'<(?:/?[A-Za-z][A-Za-z0-9:-]*(?:\s+(?:[^>"\']|"[^"]*"|\'[^\']*\')*)?\s*/?|(?:https?://|mailto:)[^>\r\n]+)>',
    re.I,
)
BARE_URL = re.compile(r'(?:https?://|www\.)[^\s<>]+')
RAW_HTML_REGIONS = re.compile(
    r'<(script|style|pre|textarea)\b[^>]*>[\s\S]*?</\1\s*>|<!--[\s\S]*?-->|<\?[\s\S]*?\?>|<![A-Z][\s\S]*?>',
    re.I,
)
BLOCK_TAGS = (
    r'address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|details|dialog|dir|div|'
    r'dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|h[1-6]|head|header|hr|html|iframe|legend|li|link|'
    r'main|menu|menuitem|meta|nav|noframes|ol|optgroup|option|p|param|section|source|summary|table|tbody|td|tfoot|'
    r'th|thead|title|tr|track|ul'
)
HTML_BLOCK_PATTERN = re.compile(
    r'^ {0,3}</?(?:' + BLOCK_TAGS + r')(?=[\s/>])[^\r\n]*(?:\r?\n(?![ \t]*\r?\n)[^\r\n]*)*',
    re.I | re.M,
)
_LINE_RE = re.compile(r'[^\r\n]*(?:\r\n|\n|\r|$)')
_INDENTED_CODE_LINE = re.compile(r'^(?: {4}|\t)')
_SCAN_TRIGGER = re.compile(r'[\\`$<\[!]|(?:https?://|www\.)')
_NON_NEWLINE = re.compile(r'[^\r\n]+')


def is_escaped(text: str, pos: int) -> bool:
    """Return True when the character at `pos` is preceded by an odd number of backslashes."""
    i = pos
    while i > 0 and text[i - 1] == '\\':
        i -= 1
    return ((pos - i) & 1) == 1


def label_key(text: str) -> str:
    return re.sub(r'\s+', ' ', text).lower()


def _merge_spans(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if len(spans) <= 1:
        return [s for s in spans if s[0] < s[1]]
    spans.sort()
    merged: list[tuple[int, int]] = []
    cur_s, cur_e = spans[0]
    for s, e in spans[1:]:
        if s >= e:
            continue
        if s <= cur_e:
            if e > cur_e:
                cur_e = e
        else:
            if cur_s < cur_e:
                merged.append((cur_s, cur_e))
            cur_s, cur_e = s, e
    if cur_s < cur_e:
        merged.append((cur_s, cur_e))
    return merged


def _apply_masks(text: str, spans: list[tuple[int, int]]) -> str:
    if not spans:
        return text
    merged = _merge_spans(spans)
    if not merged:
        return text
    parts: list[str] = []
    cursor = 0
    for s, e in merged:
        if s > cursor:
            parts.append(text[cursor:s])
        chunk = text[s:e]
        if '\n' not in chunk and '\r' not in chunk:
            parts.append(' ' * (e - s))
        else:
            parts.append(_NON_NEWLINE.sub(lambda m: ' ' * (m.end() - m.start()), chunk))
        cursor = e
    if cursor < len(text):
        parts.append(text[cursor:])
    return ''.join(parts)


def _find_closing_backticks(text: str, run: str, start: int) -> int:
    width = len(run)
    length = len(text)
    pos = start
    while True:
        hit = text.find(run, pos)
        if hit < 0:
            return -1
        end = hit + width
        if (hit == 0 or text[hit - 1] != '`') and (end == length or text[end] != '`'):
            return end
        while end < length and text[end] == '`':
            end += 1
        pos = end


def _collect_pre_spans(
    text: str,
    *,
    mask_html: bool,
    mask_raw_html: bool,
    link_definitions,
    definition_ranges,
) -> tuple[set[str] | dict, list[tuple[int, int]]]:
    pre_spans: list[tuple[int, int]] = []
    if link_definitions is not None:
        definitions = link_definitions
        if definition_ranges is not None:
            pre_spans.extend(definition_ranges)
        elif ']:' in text:
            pre_spans.extend(m.span() for m in DEFINITION.finditer(text))
    else:
        if ']:' in text:
            matches = list(DEFINITION.finditer(text))
            definitions = {label_key(m[1]) for m in matches}
            if definition_ranges is not None:
                pre_spans.extend(definition_ranges)
            else:
                pre_spans.extend(m.span() for m in matches)
        else:
            definitions = set()
            if definition_ranges is not None:
                pre_spans.extend(definition_ranges)

    # Only mask the `[^key]:` prefix of a footnote definition so inline refs/images
    # on its first line stay visible as prose without treating `[^key]:` as a ref.
    if '[^' in text:
        pre_spans.extend(m.span() for m in FOOTNOTE_DEF_PREFIX.finditer(text))

    # Indented code at a block boundary. Do not mask continued list prose.
    if '    ' in text or '\t' in text:
        previous_blank = True
        for match in _LINE_RE.finditer(text):
            line = match[0].rstrip('\r\n')
            if not line:
                previous_blank = True
                continue
            if previous_blank and _INDENTED_CODE_LINE.match(line):
                pre_spans.append(match.span())
                continue
            previous_blank = not line.strip()

    # HTML blocks used by Marked consume through the next blank line, or the
    # matching close for raw-text elements/comments. Inline tag text stays prose.
    if '<' in text:
        if mask_html:
            pre_spans.extend(m.span() for m in HTML_BLOCK_PATTERN.finditer(text))
        if mask_raw_html:
            pre_spans.extend(m.span() for m in RAW_HTML_REGIONS.finditer(text))

    return definitions, _merge_spans(pre_spans)


def masked_context(
    text: str,
    *,
    mask_images: bool = True,
    mask_html: bool = True,
    mask_raw_html: bool = True,
    link_definitions=None,
    definition_ranges=None,
    on_reference=None,
    on_image=None,
    return_masked: bool = True,
) -> str:
    definitions, pre_spans = _collect_pre_spans(
        text,
        mask_html=mask_html,
        mask_raw_html=mask_raw_html,
        link_definitions=link_definitions,
        definition_ranges=definition_ranges,
    )
    masked_spans: list[tuple[int, int]] = list(pre_spans)
    # Link destinations blanked ahead of `index` while walking nested link labels.
    future_skips: list[tuple[int, int]] = []

    length = len(text)
    bracket_cache: dict[int, int | None] = {}

    def closing_bracket(start: int) -> int | None:
        # Nested '[' met during one scan share its escape alignment, so their
        # matches (or failures) are cached; many unclosed '[' stay linear.
        if start in bracket_cache:
            return bracket_cache[start]
        stack = [start]
        pos = start + 1
        while pos < length:
            ch = text[pos]
            if ch == '\\':
                pos += 2
                continue
            if ch == '[':
                stack.append(pos)
            elif ch == ']':
                bracket_cache[stack.pop()] = pos
                if not stack:
                    return pos
            pos += 1
        for opened in stack:
            bracket_cache[opened] = None
        return None

    def closing_destination(start: int) -> int | None:
        depth = 1
        quote = None
        angle = False
        pos = start + 1
        while pos < length:
            ch = text[pos]
            if ch == '\\':
                pos += 2
                continue
            if quote:
                if ch == quote:
                    quote = None
            elif angle:
                if ch == '>':
                    angle = False
            elif ch == '<':
                angle = True
            elif ch in '"\'' and pos > start + 1 and text[pos - 1].isspace():
                quote = ch
            elif ch == '(':
                depth += 1
            elif ch == ')':
                depth -= 1
                if not depth:
                    return pos
            pos += 1
        return None

    def covered_end(pos: int) -> int:
        # Return end of any pre-mask or future destination span containing `pos`, else -1.
        nonlocal pre_idx
        while pre_idx < len(pre_spans) and pre_spans[pre_idx][1] <= pos:
            pre_idx += 1
        if pre_idx < len(pre_spans) and pre_spans[pre_idx][0] <= pos:
            return pre_spans[pre_idx][1]
        if future_skips:
            # Prune expired skips and check any covering destination span.
            keep = []
            hit_end = -1
            for s, e in future_skips:
                if e <= pos:
                    continue
                keep.append((s, e))
                if s <= pos and e > hit_end:
                    hit_end = e
            future_skips[:] = keep
            if hit_end >= 0:
                return hit_end
        return -1

    backtick_unclosed: dict[int, int] = {}
    last_display = text.rfind('$$') if '$' in text else -1
    pre_idx = 0
    index = 0
    while index < length:
        match = _SCAN_TRIGGER.search(text, index)
        if match is None:
            break
        pos = match.start()
        skip_to = covered_end(pos)
        if skip_to >= 0:
            index = skip_to
            continue
        char = text[pos]
        if char == '\\':
            if not mask_html and text[pos:pos + 2] == '\\<':
                escaped = INLINE_TAG.match(text, pos + 1)
                if escaped:
                    masked_spans.append((pos, escaped.end()))
                    index = escaped.end()
                    continue
            # TeX's escaped delimiters are structural math boundaries, not
            # ordinary Markdown escapes. Mask a complete pair only; unmatched
            # source remains prose, and backtick spans were consumed above.
            opener = text[pos:pos + 2]
            if opener in ('\\(', '\\['):
                closer = '\\)' if opener == '\\(' else '\\]'
                end = pos + 2
                while end < length:
                    if text[end] == '\\':
                        if text.startswith(closer, end):
                            break
                        end += 2
                        continue
                    if opener == '\\(' and text[end] in '\r\n':
                        break
                    end += 1
                if end < length and text.startswith(closer, end):
                    masked_spans.append((pos, end + 2))
                    index = end + 2
                    continue
            index = pos + 2
            continue
        if char == '`':
            run = BACKTICKS.match(text, pos)[0]
            after_run = pos + len(run)
            close_end = -1
            if backtick_unclosed.get(len(run), length + 1) > after_run:
                close_end = _find_closing_backticks(text, run, after_run)
                if close_end < 0:
                    backtick_unclosed[len(run)] = after_run
            if close_end >= 0:
                masked_spans.append((pos, close_end))
                index = close_end
                continue
            index = pos + 1
            continue
        if char == '$':
            delimiter = '$$' if text.startswith('$$', pos) else '$'
            dlen = len(delimiter)
            end = pos + dlen
            if delimiter == '$$' and last_display < end:
                index = pos + 1
                continue
            closed = False
            while end < length:
                c = text[end]
                if c == '\\':
                    end += 2
                    continue
                if dlen == 1 and c in '\r\n':
                    break
                if c == '$' and (dlen == 1 or text.startswith('$$', end)):
                    masked_spans.append((pos, end + dlen))
                    index = end + dlen
                    closed = True
                    break
                end += 1
            if closed:
                continue
            index = pos + 1
            continue
        if char == '<':
            tag = INLINE_TAG.match(text, pos)
            if tag:
                if mask_html:
                    masked_spans.append((pos, tag.end()))
                index = tag.end()
                continue
            index = pos + 1
            continue
        if char == '[' or (char == '!' and pos + 1 < length and text[pos + 1] == '['):
            image = char == '!'
            start = pos + 1 if image else pos
            close = closing_bracket(start)
            if close is not None:
                after = close + 1
                end = None
                reference_key = None
                dest_span = None
                if after < length and text[after] == '(':
                    tail = closing_destination(after)
                    if tail is not None:
                        end = tail + 1
                        dest_span = (after, end)
                        if image and on_image is not None:
                            on_image(pos, end, after + 1, tail)
                elif after < length and text[after] == '[':
                    tail = closing_bracket(after)
                    if tail is not None:
                        key = text[after + 1:tail] or text[start + 1:close]
                        reference_key = label_key(key)
                        if reference_key in definitions:
                            end = tail + 1
                            dest_span = (after, end)
                else:
                    reference_key = label_key(text[start + 1:close])
                    if reference_key in definitions:
                        end = close + 1
                if on_reference is not None and end is not None and reference_key is not None:
                    on_reference(reference_key, image, pos, after, end)
                if image and end is not None:
                    if mask_images:
                        masked_spans.append((pos, end))
                    index = end
                    continue
                if dest_span is not None:
                    masked_spans.append(dest_span)
                    future_skips.append(dest_span)
                # Continue through link label so nested code/math/tags are masked.
            index = pos + 1
            continue
        if char == '!':
            index = pos + 1
            continue
        # Bare URL (`http://`, `https://`, `www.`)
        if pos == 0 or not text[pos - 1].isalnum():
            url = BARE_URL.match(text, pos)
            if url:
                masked_spans.append((pos, url.end()))
                index = url.end()
                continue
        index = match.end()
    return _apply_masks(text, masked_spans) if return_masked else ''


def extract_image_destination(text: str, left: int, right: int) -> tuple[str, int, int] | None:
    """Parse an inline Markdown image destination inside `(...)`."""
    while left < right and text[left].isspace():
        left += 1
    if left < right and text[left] == '<':
        left += 1
        target_end = text.find('>', left, right)
        if target_end < 0:
            return None
    else:
        target_end = left
        while target_end < right and not text[target_end].isspace():
            target_end += 1
    return text[left:target_end], left, target_end


def inline_images(text: str, *, definition_ranges=None) -> list[tuple[str, int, int, int, int]]:
    """Inline images with exact source and destination spans (Python characters)."""
    images: list[tuple[str, int, int, int, int]] = []
    if '![' not in text:
        return images

    def collect(start: int, end: int, left: int, right: int) -> None:
        parsed = extract_image_destination(text, left, right)
        if parsed is not None:
            url, target_left, target_right = parsed
            images.append((url, start, end, target_left, target_right))

    masked_context(text, on_image=collect, definition_ranges=definition_ranges, return_masked=False)
    return images
