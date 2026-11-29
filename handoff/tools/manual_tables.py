"""Remove genuinely empty table rows/columns without changing registry data."""
from html import unescape
import re


def meaningful(value):
    text = unescape(re.sub(r'<[^>]*>', '', str(value))).strip().casefold()
    return text not in ('', '-', '—', '–', 'none', 'n/a')


def compact(headers, rows):
    rows = [row for row in rows if any(meaningful(cell) for cell in row)]
    if not rows:
        return [], []
    keep = [i for i in range(len(headers)) if any(i < len(row) and meaningful(row[i]) for row in rows)]
    return [headers[i] for i in keep], [[row[i] if i < len(row) else '' for i in keep] for row in rows]


def compact_html(text):
    def table(match):
        source = match[0]
        found = re.findall(r'<tr\b[^>]*>(.*?)</tr>', source, re.S)
        if not found:
            return source
        headers = re.findall(r'<th\b[^>]*>.*?</th>', found[0], re.S)
        rows = [re.findall(r'<td\b[^>]*>.*?</td>', row, re.S) for row in found[1:]]
        if not headers or any(len(row) != len(headers) for row in rows):
            return source
        headers, rows = compact(headers, rows)
        if not headers:
            return ''
        return ('<table><thead><tr>' + ''.join(headers) + '</tr></thead><tbody>' +
                ''.join('<tr>' + ''.join(row) + '</tr>' for row in rows) + '</tbody></table>')
    return re.sub(r'<table\b[^>]*>.*?</table>', table, text, flags=re.S)


def compact_markdown(text):
    lines = text.splitlines()
    result = []
    i = 0
    while i < len(lines):
        if (lines[i].lstrip().startswith('|') and i + 1 < len(lines) and
                re.fullmatch(r'[\s|:\-]+', lines[i + 1])):
            end = i + 2
            while end < len(lines) and lines[end].lstrip().startswith('|'):
                end += 1
            split = lambda row: [v.strip() for v in re.split(r'(?<!\\)\|', row.strip().strip('|'))]
            headers, rows = compact(split(lines[i]), [split(row) for row in lines[i+2:end]])
            if headers:
                result.append('| ' + ' | '.join(headers) + ' |')
                result.append('| ' + ' | '.join('---' for _ in headers) + ' |')
                result.extend('| ' + ' | '.join(row) + ' |' for row in rows)
            i = end
        else:
            result.append(lines[i]); i += 1
    return '\n'.join(result) + '\n'
