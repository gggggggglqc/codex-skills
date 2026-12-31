"""Deterministic deliverables shared by every reconciliation specialty.

A specialty supplies a reporting.Report plus optional structured facts. This
module writes the workbook shell, the full markdown narrative and the
DingTalk reply so every platform produces identical files from the same data.
"""
from collections import Counter
from decimal import Decimal
from pathlib import Path
import datetime
import re
import zipfile

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

from reporting import HEADERS, Report, VERSION, display, jump, style_table, title_line

MONEY = '#,##0.00'
INTEGER = '#,##0'
_PENDING_JUMPS = {}


def month_label(month):
    parts = str(month or '').strip().replace('/', '-').split('-')
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        return f"{int(parts[0])}年{int(parts[1])}月"
    return str(month or '')


def date_stamp(value=None, override=None):
    for candidate in (override, value):
        if candidate:
            digits = ''.join(ch for ch in str(candidate)[:10] if ch.isdigit())
            if len(digits) >= 8:
                return digits[:8]
    return datetime.date.today().strftime('%Y%m%d')


def standard_xlsx(month, subject, stamp):
    return f"{month_label(month)}_产销核算_{subject}_{stamp}.xlsx"


def _cell(value):
    return float(value) if isinstance(value, Decimal) else value


def _text_width(value):
    return sum(2 if ord(ch) > 127 else 1 for ch in ('' if value is None else str(value)))


def auto_widths(headers, rows, minimum=10, maximum=56):
    widths = []
    for index, header in enumerate(headers):
        width = _text_width(header) + 2
        for row in list(rows)[:200]:
            if index < len(row):
                width = max(width, min(_text_width(row[index]), maximum))
        widths.append(max(minimum, min(maximum, width + 2)))
    return widths


def workbook():
    book = Workbook()
    book.remove(book.active)
    return book


def sheet(book, name, headers, rows, *, title=None, widths=None, formats=None,
          status_col=None, height=22):
    ws = book.create_sheet(name)
    header_row = 1
    if title:
        title_line(ws, 1, title, len(headers))
        header_row = 2
    ws.append(list(headers))
    for row in rows:
        ws.append([_cell(value) for value in row])
    style_table(ws, widths or auto_widths(headers, rows), header_row, header_row,
                formats, status_col, height)
    return ws


def text_lines(ws, row, lines, span=1, *, bold_first=False):
    for index, value in enumerate(lines):
        cell = ws.cell(row + index, 1, value)
        cell.data_type = 's'
        if span > 1:
            ws.merge_cells(start_row=row + index, start_column=1,
                           end_row=row + index, end_column=span)
        cell.alignment = Alignment(wrap_text=True, vertical='top')
        if bold_first and index == 0:
            cell.font = Font(name='Microsoft YaHei', size=11, bold=True, color='234557')
    return row + len(lines)


def overview(book, report, *, extra=None):
    ws = book.create_sheet('核对总览')
    report.excel(ws)
    pending = []
    for index, row in enumerate(report.ordered()):
        detail = row[-1]
        if detail and detail not in book.sheetnames:
            cell = ws.cell(5 + index, 8)
            if cell.value == detail:
                cell.hyperlink = None
                cell.font = Font(color='1166AD', underline='single')
                pending.append((cell, detail))
    if pending:
        _PENDING_JUMPS[id(book)] = pending
    if extra:
        row = ws.max_row + 2
        for heading, values in extra:
            row = text_lines(ws, row, [heading], 8, bold_first=True)
            row = text_lines(ws, row, values, 8)
            row += 1
    return ws


def link_sheets(book, ws, report, start_row=5):
    for index, row in enumerate(report.ordered()):
        detail = row[-1]
        if detail and detail in book.sheetnames:
            cell = ws.cell(start_row + index, 8)
            if cell.value == detail:
                jump(cell, detail)


def _fixed_datetime(stamp=None, path=None):
    digits = ''.join(ch for ch in str(stamp or '') if ch.isdigit())[:8]
    if len(digits) != 8:
        tail = Path(path).stem.rsplit('_', 1)[-1] if path else ''
        digits = tail if len(tail) == 8 and tail.isdigit() else '20000101'
    try:
        return datetime.datetime.strptime(digits, '%Y%m%d')
    except ValueError:
        return datetime.datetime(2000, 1, 1)


def _normalize_xlsx(path, fixed):
    temp = Path(str(path) + '.tmp')
    stamp_text = fixed.strftime('%Y-%m-%dT%H:%M:%SZ').encode('utf-8')
    with zipfile.ZipFile(path, 'r') as source, zipfile.ZipFile(temp, 'w', zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            content = source.read(info.filename)
            if info.filename == 'docProps/core.xml':
                for tag in (b'created', b'modified'):
                    content = re.sub(
                        rb'(<dcterms:' + tag + rb'\b[^>]*>)[^<]*(</dcterms:' + tag + rb'>)',
                        lambda match: match.group(1) + stamp_text + match.group(2),
                        content,
                    )
            entry = zipfile.ZipInfo(info.filename, date_time=fixed.timetuple()[:6])
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = info.external_attr
            target.writestr(entry, content)
    temp.replace(path)


def save(book, path, stamp=None):
    path = Path(path)
    for cell, sheet_name in _PENDING_JUMPS.pop(id(book), []):
        if sheet_name in book.sheetnames:
            jump(cell, sheet_name)
    book.active = 0
    fixed = _fixed_datetime(stamp, path)
    book.properties.created = fixed
    book.properties.modified = fixed
    book.properties.creator = 'production-sales-finance-reconciliation'
    book.properties.lastModifiedBy = 'production-sales-finance-reconciliation'
    book.save(path)
    _normalize_xlsx(path, fixed)
    return path


def merge_reports(title, scope, reports):
    merged = Report(title, scope)
    for report in reports:
        for row in report.ordered():
            merged.add(*row)
    return merged


def narrative_lines(report, *, meta=None, sections=None, notes=None):
    lines = [f"# {report.title} 核对报告", "", f"**技能版本：{VERSION}**", ""]
    if meta:
        lines.extend([f"- {label}：{value}" for label, value in meta])
        lines.append("")
    lines.extend(["## 核对结论", "", f"**{report.headline()}**", "", report.scope, "",
                  "| " + " | ".join(HEADERS) + " |",
                  "|---|---|---|---:|---:|---:|---|---|"])
    for row in report.ordered():
        lines.append("| " + " | ".join(display(value) for value in row) + " |")
    lines.extend(["", "差额按左侧减右侧计算；空白或 — 表示不适用或无法比较。", ""])
    for title, body in sections or []:
        lines.extend([f"## {title}", ""])
        lines.extend([body] if isinstance(body, str) else list(body))
        lines.append("")
    lines.extend(["## 说明", ""])
    for note in notes or ['本报告由技能内置脚本按核对结果自动生成。', '全程只读，未修改业务数据。']:
        lines.append(f"- {note}")
    lines.append("")
    return "\n".join(lines)


def write_narrative(report, path, *, meta=None, sections=None, notes=None):
    path = Path(path)
    path.write_text(narrative_lines(report, meta=meta, sections=sections, notes=notes),
                    encoding='utf-8')
    return path


def reply_text(report, month, subject, *, tab='核对总览', extra=None):
    rows = report.ordered()
    counts = Counter(row[1] for row in rows)
    diff = [row for row in rows if row[1] == '有差异']
    failed = [row for row in rows if row[1] == '取数失败']
    pending = [row for row in rows if row[1] in ('待核', '缺数据')]
    ok = [row for row in rows if row[1] in ('一致', '暂核一致')]
    skipped = [row for row in rows if row[1] in ('未执行', '仅取数', '无可比记录')]
    label = month_label(month)
    lines = []
    if diff:
        lines.append(f"{label} {subject}有差异，{len(diff)}项需排查。")
        top = diff[0]
        direction = (top[6] or '').split('。')[0] if top[6] else ''
        detail = f"共核对{len(rows)}项：{report.headline()}。"
        if direction:
            detail += f"最大差异「{top[0]}」：{direction}。"
        lines.append(detail)
        lines.append(f"请查看「{tab}」，优先核实「{top[0]}」差异明细。")
    elif failed or (pending and not ok):
        lines.append(f"{label} {subject}部分完成，{len(failed) + len(pending)}项暂无法判断。")
        states = f"待核 {counts['待核']} 项、缺数据 {counts['缺数据']} 项、取数失败 {counts['取数失败']} 项"
        lines.append(f"已核一致 {len(ok)} 项；{states}。")
        lines.append(f"请查看「{tab}」，补齐数据后复核。")
    elif pending:
        lines.append(f"{label} {subject}部分完成，{len(pending)}项待核。")
        lines.append(f"已核一致 {len(ok)} 项，待核 {counts['待核']} 项、缺数据 {counts['缺数据']} 项。"
                     f"先看「{pending[0][0]}」：{pending[0][6] or pending[0][2]}。")
        lines.append(f"请查看「{tab}」，补齐数据后复核。")
    elif ok:
        temporary = counts['暂核一致'] > 0
        result = '暂核一致' if temporary else '一致'
        suffix = '（未结账暂核口径）' if temporary else ''
        lines.append(f"{label} {subject}核对完成，已核范围内{result}{suffix}。")
        lines.append(f"共核对{len(rows)}项：{report.headline()}，差额为0.00。")
        lines.append(f"详见 Excel「{tab}」。")
    else:
        lines.append(f"{label} {subject}尚未执行，暂无法给出结论。")
        lines.append(f"共{len(skipped)}项未执行或无可比记录；{report.headline()}。")
        lines.append(f"请查看「{tab}」及结果说明，补齐数据后执行。")
    if extra:
        lines.append(extra)
    lines.append(f"技能版本：{VERSION}")
    lines.append("—— 小钉自动核对")
    return "\n".join(lines[:8]) + "\n"


def write_reply(report, path, month, subject, *, tab='核对总览', extra=None):
    path = Path(path)
    path.write_text(reply_text(report, month, subject, tab=tab, extra=extra), encoding='utf-8')
    return path


def write_deliverables(directory, month, subject, report, *, stamp=None, queried_at=None,
                       tab='核对总览', meta=None, sections=None, notes=None, reply_extra=None):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    write_narrative(report, directory / '核对报告.md', meta=meta, sections=sections, notes=notes)
    write_reply(report, directory / '钉钉回复.txt', month, subject, tab=tab, extra=reply_extra)
    return date_stamp(queried_at, stamp)
