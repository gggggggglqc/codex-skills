"""Check the body only of a full department draft. Reads files or stdin, never writes."""
import argparse
from html.parser import HTMLParser
from pathlib import Path
import re
import sys


class Body(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.headings = []
        self.title = None

    def handle_starttag(self, tag, attrs):
        if tag in ('h3', 'h4', 'p', 'br', 'div', 'li', 'tr'):
            self.parts.append('\n')
        if tag == 'h3':
            self.title = []

    def handle_data(self, data):
        self.parts.append(data)
        if self.title is not None:
            self.title.append(data)

    def handle_endtag(self, tag):
        if tag == 'h3' and self.title is not None:
            self.headings.append(''.join(self.title))
            self.title = None
        if tag in ('h3', 'h4', 'p', 'li', 'div', 'tr'):
            self.parts.append('\n')


def clean(s):
    return re.sub(r'\s+', '', re.sub(r'^#{1,6}\s+', '', s.strip())).rstrip('：:')


def check(raw, html=False):
    template = (Path(__file__).resolve().parents[1] / 'references/zentao.md').read_text(encoding='utf-8').split('```text')[1].split('```')[0]
    expected = [clean(s) for s in template.splitlines() if re.match(r'^\d+\.', s)]
    errors = []
    if html:
        body = Body()
        body.feed(raw)
        body.close()
        if [clean(s) for s in body.headings] != expected:
            errors.append('HTML 正文须用十个有序 h3 标题')
        raw = ''.join(body.parts)
    elif re.search(r'</?(?:table|tr|td|th|p|br|h[1-6]|div|li|ol|ul)\b', raw, re.I):
        errors.append('草稿混入 HTML 标签')
    lines = [clean(s) for s in raw.splitlines() if s.strip()]
    if any(clean(s) not in expected for s in raw.splitlines() if re.match(r'^#{1,3}\s+\d+[.、]', s)):
        errors.append('检查多余章节')
    heads = [s for s in lines if s in expected]
    if heads != expected or lines[:1] != expected[:1]:
        errors.append('请从需求背景开始，按模板保留十段且各出现一次')
    else:
        positions = [lines.index(h) for h in expected]
        for i in (0, 1):
            section = iter(lines[positions[i]+1:positions[i+1]])
            fields = [clean(s) for s in template.splitlines() if s.startswith('（')]
            for field in (fields[:2] if i == 0 else fields[2:]):
                if not any(s.startswith(field) for s in section):
                    errors.append('缺少或错序的子项 ' + field)
                    break
        if positions[3] == positions[2]+1:
            errors.append('产品设计为空')
    if re.search(r'(?m)^\s*(?:#+\s*)?(?:[一二三四五六七八九十]+[、.]|\d+[.、])?(?:确认记录|待确认事项|页面标题|页面类型|模块路径)(?:[：:]|\s*$)', raw):
        errors.append('请移出页面信息头、确认记录和待确认事项')
    if '〔按选定风格' in raw:
        errors.append('仍有模板占位提示')
    return errors


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file', help='UTF-8 body file or - for stdin')
    parser.add_argument('--html', action='store_true')
    args = parser.parse_args()
    data = sys.stdin.buffer.read() if args.file == '-' else Path(args.file).read_bytes()
    issues = check(data.decode('utf-8-sig'), args.html)
    print('\n'.join(issues) if issues else '正文结构检查通过，业务规则和图文仍需核对')
    sys.exit(int(bool(issues)))
