"""Readable result summaries. Each row describes one comparison, never a query state."""
from collections import Counter
from decimal import Decimal
from pathlib import Path

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.hyperlink import Hyperlink

VERSION = (Path(__file__).resolve().parents[1] / "VERSION").read_text(encoding="utf-8").splitlines()[0]
NUMBER = '#,##0.00####;[Red]-#,##0.00####;0.00'
STATES = {
    "有差异": ("FDE6E2", "9E3225"), "取数失败": ("FDE6E2", "9E3225"),
    "缺数据": ("FCE9CF", "8A470B"), "待核": ("FFF2CE", "80570C"),
    "未执行": ("EBEEF5", "495978"), "仅取数": ("EBEEF5", "495978"),
    "无可比记录": ("F1F3F5", "526171"), "暂核一致": ("DEECF8", "215880"),
    "一致": ("DCF3EB", "116456"),
}
HEADERS = ("核对项", "结论", "比较口径（左 / 右）", "左侧", "右侧", "差额（左－右）", "发现与下一步", "查看明细")


def status(count, differences=0, pending=0, missing=0):
    if differences:
        return "有差异"
    if missing:
        return "缺数据"
    if pending:
        return "待核"
    return "一致" if count else "无可比记录"


def decimal(value):
    return None if value in (None, "") else Decimal(str(value))


def display(value):
    if value is None or value == "":
        return "—"
    if isinstance(value, Decimal):
        if value and abs(value) < Decimal("0.000001"):
            return format(value.normalize(), "f")
        number = f"{value:,.6f}".rstrip("0").rstrip(".")
        whole, _, tail = number.partition(".")
        return whole + "." + tail.ljust(2, "0")
    return str(value).replace("|", "／").replace("\n", " ")


def title_line(ws, number, value, cols, main=False):
    ws.merge_cells(start_row=number, end_row=number, start_column=1, end_column=cols)
    cell = ws.cell(number, 1)
    cell.value = value
    cell.data_type = "s"
    cell.font = Font(name="Microsoft YaHei", size=14 if main else 11, bold=main,
                     color="FFFFFF" if main else "234557")
    cell.fill = PatternFill("solid", fgColor="16334A" if main else "EBF4F6")
    cell.alignment = Alignment(vertical="center", wrap_text=True, indent=1)
    ws.row_dimensions[number].height = 35 if main else 30


def style_table(ws, widths, header=1, freeze=1, formats=None, status_col=None, height=22):
    ws.sheet_view.showGridLines = False
    ws.freeze_panes = f"{get_column_letter(freeze + 1)}{header + 1}"
    ws.auto_filter.ref = f"A{header}:{get_column_letter(len(widths))}{ws.max_row}"
    for index, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(index)].width = width
    ws.row_dimensions[header].height = 36
    for cell in ws[header]:
        cell.fill = PatternFill("solid", fgColor="23566C")
        cell.font = Font(name="Microsoft YaHei", size=10, color="FFFFFF", bold=True)
        cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    body = Alignment(vertical="center", wrap_text=height > 25)
    shade = PatternFill("solid", fgColor="F2F7FA")
    for index, row in enumerate(ws.iter_rows(min_row=header + 1), header + 1):
        ws.row_dimensions[index].height = height
        for c in row:
            if isinstance(c.value, str):
                c.data_type = "s"
            if formats and c.column in formats and c.value is not None:
                c.number_format = formats[c.column]
            c.alignment = body
            if index % 2:
                c.fill = shade
            if c.column == status_col and c.value in STATES:
                bg, fg = STATES[c.value]
                c.fill = PatternFill("solid", fgColor=bg)
                c.font = Font(bold=True, color=fg)
                c.alignment = Alignment(vertical="center", horizontal="center")
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_title_rows = f"1:{header}"


def jump(cell, sheet, row=1):
    cell.hyperlink = Hyperlink(ref=cell.coordinate, location=f"'{sheet.replace(chr(39), chr(39)*2)}'!A{row}")
    cell.font = Font(color="1166AD", underline="single")


class Report:
    def __init__(self, title, scope):
        self.title, self.scope, self.rows = title, scope, []

    def add(self, item, state, basis="", left=None, right=None, delta=None, note="", detail=""):
        if state not in STATES:
            raise ValueError(f"未知核对结果 {state}")
        if state == "一致" and left is None and right is None and not note:
            raise ValueError("一致结论需保留可比证据")
        if state == "有差异" and delta is not None:
            if delta == 0:
                note = "正负差额抵消。" + note
            elif " / " in basis:
                a, b = basis.split(" / ", 1)
                note = f"{a}比{b}{'多' if delta > 0 else '少'} {display(abs(delta))}。" + note
        self.rows.append((item, state, basis, left, right, delta, note, detail))

    def ordered(self):
        return sorted(self.rows, key=lambda row: list(STATES).index(row[1]))

    def headline(self):
        counts = Counter(r[1] for r in self.rows)
        return "  ·  ".join(f"{s} {counts[s]} 项" for s in STATES if counts[s]) or "未执行"

    def markdown(self, path):
        lines = [f"# {self.title}", "", f"**{self.headline()}**", "", self.scope, "",
                 "| " + " | ".join(HEADERS) + " |", "|---|---|---|---:|---:|---:|---|---|"]
        for row in self.ordered():
            lines.append("| " + " | ".join(map(display, row)) + " |")
        lines.extend(["", "差额按左侧减右侧计算。空白或 — 表示不适用或无法比较。", "", f"技能版本：{VERSION}", ""])
        path.write_text("\n".join(lines), encoding="utf-8")

    def excel(self, ws):
        title_line(ws, 1, self.title, len(HEADERS), True)
        title_line(ws, 2, f"技能版本：{VERSION}    |    {self.headline()}", len(HEADERS))
        title_line(ws, 3, self.scope, len(HEADERS))
        ws.row_dimensions[3].height = 44
        ws.append(HEADERS)
        for row in self.ordered():
            ws.append(row)
            if row[-1] in ws.parent.sheetnames:
                jump(ws.cell(ws.max_row, 8), row[-1])
        style_table(ws, [26, 15, 29, 20, 20, 20, 49, 20], 4, 2,
                    {4: NUMBER, 5: NUMBER, 6: NUMBER}, 2, 46)
        for cell in ws["G"][4:]:
            if len(cell.value or "") > 53:
                ws.row_dimensions[cell.row].height = min(300, 18*(len(cell.value)//23+1))
        for row in ws.iter_rows(min_row=5, min_col=4, max_col=6):
            for c in row:
                if isinstance(c.value, int):
                    c.number_format = '#,##0'
                elif isinstance(c.value, Decimal) and c.value and abs(c.value) < Decimal('0.000001'):
                    c.number_format = '0.00E+00'
        ws.sheet_properties.tabColor = "167A72"


def extraction_note(directory, label, month, scope, next_step, skipped=""):
    """An extraction is evidence, not a completed reconciliation."""
    lines = [f"# {month}  {label}", "", "**仅取数，尚未比对。**", "", scope, ""]
    if skipped:
        lines.extend([f"未执行项包括{skipped}。", ""])
    lines.extend([next_step, "", f"技能版本：{VERSION}", ""])
    (directory/"取数说明.md").write_text("\n".join(lines),encoding="utf-8")
