"""Text content as lines and style runs, shared by every writer that keeps text editable.

The SVG writer turns the runs into tspans and the PSD writer into type-layer style runs, so
both split the text in the same places and read the same per-character styles.
No Blender dependency.
"""

PLAIN = (False, False, False, False, 0)      # bold, italic, underline, small caps, material slot


def source_text(info):
    return str(info['body']).replace('\r\n', '\n')


def style_at(info, index):
    formats = info.get('formats', [])
    return tuple(formats[index]) if index < len(formats) else PLAIN


def lines(info):
    """[[(text, style, index of its first character in the whole text), ...], ...], one list per line."""
    text = source_text(info)
    out, start = [], 0
    for line in text.split('\n'):
        runs, cursor = [], 0
        while cursor < len(line):
            style = style_at(info, start + cursor)
            end = cursor + 1
            while end < len(line) and style_at(info, start + end) == style:
                end += 1
            runs.append((line[cursor:end], style, start + cursor))
            cursor = end
        out.append(runs)
        start += len(line) + 1
    return out


def line_step(info):
    """Distance between baselines, in the text's own units."""
    return float(info['size']) * float(info.get('space_line', 1))


def underline_band(info):
    """(top, bottom) of the underline below the baseline, in the text's own units, down positive.

    Blender draws it ``underline_height`` thick with its top edge 0.05 - ``underline_position`` below the baseline."""
    top = (0.05 - float(info.get('underline_position', 0))) * float(info['size'])
    return top, top + float(info.get('underline_height', .05)) * float(info['size'])
