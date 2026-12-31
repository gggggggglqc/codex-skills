"""Build the unit-cost workbook from the calculated data, including offline JSON results."""
import argparse
import json
from collections import Counter
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, PatternFill

from deliverables import date_stamp, month_label, write_narrative, write_reply
from reporting import VERSION, NUMBER, Report, decimal, jump, style_table, title_line

PRODUCT = {
    "production_unit_cost": "生产单价", "reduce_material_cost_unit": "还原材料",
    "reduce_labor_cost_unit": "还原人工", "reduce_workshop_cost_unit": "还原制费",
    "reduce_outside_cost_unit": "还原委外", "finish_quantity": "完工量",
    "restored_unit_total": "还原合计", "production_minus_restored_unit": "生产减还原",
}
CHILD = {
    "pick_cost_per_finished_unit": "每件领用成本", "pick_unit_cost": "领用单价",
    "pick_quantity_per_finished_unit": "每件用量", "pick_quantity": "领用量", "pick_cost": "领用金额",
}
PERIODS = ("previous", "current", "difference", "mom_rate")


def value(row, period, key):
    return decimal((row.get(period) or {}).get(key))


def classify(row, field, child=False):
    old, new = row.get("previous"), row.get("current")
    if old is None and new is None:
        return "待核"
    if old is None:
        return "仅本月领用" if child else "仅本月完工"
    if new is None:
        return "仅上月领用" if child else "仅上月完工"
    change = value(row, "difference", field)
    if change is None:
        return "待核"
    return "上涨" if change > 0 else "下降" if change < 0 else "持平"


def explain(row, fields, changed):
    notes = ["工厂或完工仓有增减"] if changed else []
    months = [p for p in PERIODS[:2] if row[p] is not None]
    if len(months) == 1:
        notes.append("单期记录，环比留空")
    missing = [label for k, label in fields.items() if any(value(row, p, k) is None for p in months)]
    if missing:
        notes.append("待核 " + "、".join(missing))
    if len(months) == 2:
        zeros = [label for k, label in fields.items() if value(row, "previous", k) == 0
                 and value(row, "current", k) not in (None, 0)]
        if zeros:
            notes.append("上月为零 " + "、".join(zeros))
    return "。".join(notes)


def ranked(rows, field):
    return sorted(rows, key=lambda r: (value(r, "difference", field) is None,
                                        -abs(value(r, "difference", field) or 0), r["material_code"]))


def report_for(result):
    old, new = result["previous_month"], result["current_month"]
    coverage = result.get("coverage", {})
    scope = [f"对比 {old} 与 {new} 的生产成本单价、还原单价及直接下级领用。差额按本月减上月，上月为零或缺数时环比留空。"]
    filters = "、".join(f"{k} {v}" for k, v in result.get("filters", {}).items() if v)
    if filters:
        scope.append(f"筛选：{filters}。")
    for month in (old, new):
        c = coverage.get(month, {})
        scope.append(f"{month} 共 {c.get('root_rows', 0):,} 行，排除 {c.get('excluded_roots', 0):,} 行，"
                     f"未还原 {c.get('unrestored_roots', 0):,} 行。")
    report = Report(f"{old} → {new}  生产成本单价环比", "".join(scope))
    tabs = [
        ("成品单价环比", "finished_products", PRODUCT, False),
        ("同厂同仓", "finished_by_warehouse", PRODUCT, False),
        ("下级领用环比", "direct_materials", CHILD, True),
    ]
    for name, source, fields, child in tabs:
        rows = result.get(source, [])
        primary = next(iter(fields))
        states = Counter(classify(r, primary, child) for r in rows)
        up, down, flat = (states[s] for s in ("上涨", "下降", "持平"))
        old_only = sum(v for k, v in states.items() if k.startswith("仅上月"))
        new_only = sum(v for k, v in states.items() if k.startswith("仅本月"))
        pending = sum(1 for r in rows if classify(r, primary, child) == "待核" or (
            r.get("previous") is not None and r.get("current") is not None
            and any(value(r, p, k) is None for k in fields for p in PERIODS[:2])))
        comparable = up + down + flat
        state = "无可比记录" if not rows else "待核" if pending else "一致" if comparable else "无可比记录"
        note = (f"两期可比 {comparable} 组：上涨 {up}、下降 {down}、持平 {flat}；"
                f"仅上月 {old_only}、仅本月 {new_only}；待核 {pending}。")
        report.add(name, state, "本月 / 上月", note=note, detail="核对总览")
    return report


def write_outputs(result, path, stamp=None):
    report = report_for(result)
    old, new = result["previous_month"], result["current_month"]
    effective = date_stamp(result.get("queried_at"), stamp)
    filters = "、".join(f"{k} {v}" for k, v in result.get("filters", {}).items() if v)
    meta = [("账期", f"{month_label(old)} → {month_label(new)}"),
            ("筛选范围", filters or "全部成品、工厂、完工仓"),
            ("报告日期", f"{effective[:4]}-{effective[4:6]}-{effective[6:]}")]
    coverage = result.get("coverage", {})
    coverage_lines = [
        f"{month}：根行 {coverage.get(month, {}).get('root_rows', 0):,}，"
        f"排除 {coverage.get(month, {}).get('excluded_roots', 0):,}，"
        f"未还原 {coverage.get(month, {}).get('unrestored_roots', 0):,}。"
        for month in (old, new)
    ]
    sections = [("范围与覆盖", coverage_lines)]
    attention = [f"- {row[0]}（{row[1]}）：{row[6] or row[2]}" for row in report.ordered()
                 if row[1] not in ("一致", "暂核一致", "无可比记录")]
    if attention:
        sections.append(("需关注项", attention))
    notes = ["金额单位为元，单价为元；环比=(本月-上月)/上月，上月为零或缺数时留空。",
             "涨跌仅反映两期差异，不代表核算错误；暂算、缺字段及范围变化请按明细复核。",
             "本报告由技能内置脚本按核对结果自动生成。", "全程只读，未修改业务数据。"]
    directory = Path(path).parent
    write_narrative(report, directory / "核对报告.md", meta=meta, sections=sections, notes=notes)
    states = Counter(classify(r, next(iter(PRODUCT)), False) for r in result.get("finished_products", []))
    comparable = states["上涨"] + states["下降"] + states["持平"]
    single = sum(v for k, v in states.items() if k.startswith("仅"))
    extra = (f"成品生产单价两期可比 {comparable} 组（上涨 {states['上涨']}、下降 {states['下降']}、"
             f"持平 {states['持平']}），仅单期 {single} 组。")
    write_reply(report, directory / "钉钉回复.txt", new or old, "生产成本单价环比",
                tab="核对总览", extra=extra)


def render(result, path, *, stamp=None):
    old, new = result["previous_month"], result["current_month"]
    wb = Workbook()
    ws = wb.active
    ws.title = "核对总览"
    title_line(ws, 1, f"生产成本单价环比    {old}  →  {new}（元）", 10, True)
    filters = "   ".join(f"{k} {v}" for k, v in result.get("filters", {}).items() if v)
    title_line(ws, 2, f"技能版本：{VERSION}    {filters}    差额按本月减上月计算。上月为零或缺数时，环比留空。", 10)
    coverage = []
    for month in (old, new):
        c = result["coverage"][month]
        coverage.append(f"{month} 共 {c['root_rows']:,} 行，排除 {c['excluded_roots']:,} 行，未还原 {c['unrestored_roots']:,} 行")
    title_line(ws, 3, "    |    ".join(coverage), 10)
    ws.append(["点击查看明细", "两期可比", "上涨", "下降", "持平", "仅上月", "仅本月", "两期待核", "主要指标", "范围提示"])
    changed = {r["material_code"] for r in result["finished_by_warehouse"]
               if r["previous"] is None or r["current"] is None}
    tabs = [
        ("成品单价环比", "finished_products", {"material_code": "成品"}, PRODUCT),
        ("同厂同仓", "finished_by_warehouse", {"material_code": "成品", "factory_code": "工厂", "warehouse_code": "完工仓"}, PRODUCT),
        ("下级领用环比", "direct_materials", {"material_code": "成品", "child_code": "直接下级物料",
          "factory_code": "工厂", "warehouse_code": "完工仓", "send_warehouse_code": "领料仓"}, CHILD),
    ]
    highlights = []
    for name, source, dims, fields in tabs:
        primary = next(iter(fields))
        rows = ranked(result[source], primary)
        child = fields is CHILD
        states = Counter(classify(r, primary, child) for r in rows)
        counts = [states[s] for s in ("上涨", "下降", "持平")]
        ws.append([name, sum(counts), *counts, sum(v for k,v in states.items() if k.startswith("仅上月")),
                   sum(v for k,v in states.items() if k.startswith("仅本月")), states["待核"], fields[primary], "仅直接领用" if child else "按同厂仓" if source == "finished_by_warehouse" else "含厂仓变动"])
        jump(ws.cell(ws.max_row, 1), name)
        page = wb.create_sheet(name)
        # Keep all absolute changes together before the detailed four-column sets.
        columns = [(p, primary) for p in PERIODS] + [("difference", k) for k in list(fields)[1:]]
        columns += [(p, k) for k in list(fields)[1:] for p in ("previous", "current", "mom_rate")]
        labels = {"previous": old, "current": new, "difference": "变动", "mom_rate": "环比"}
        page.append([*dims.values(), "变动方向", *(f"{fields[k]}\n{labels[p]}" for p, k in columns), "口径说明"])
        for r in rows:
            page.append([*(r[k] for k in dims), classify(r, primary, child),
                         *(value(r, p, k) for p, k in columns),
                         explain(r, fields, source == "finished_products" and r["material_code"] in changed)])
        widths = [25 if k in ("material_code","child_code") else 13 for k in dims]
        formats = {i: ('0.00%;[Red]-0.00%;0.00%' if p == "mom_rate" else NUMBER)
                   for i,(p,_) in enumerate(columns, len(dims)+2)}
        style_table(page, [*widths, 16, *([18]*len(columns)), 55], freeze=len(dims)+1, formats=formats, height=32)
        page.sheet_properties.tabColor = "11776E" if child else "23566C"
        if source != "finished_by_warehouse":
            highlights.append((name, fields, [(i,r) for i,r in enumerate(rows, 2) if value(r,"difference",primary)][:5]))
    style_table(ws, [24, 22, 15, 15, 15, 14, 16, 16, 18, 18], 4, 1)
    ws.auto_filter.ref = None
    for name, fields, top in highlights:
        child = fields is CHILD
        primary = next(iter(fields))
        note = "直接下级按每件成品领用成本变动的绝对值排序，领用单价和用量分开看。" if child else "成品按生产单价变动绝对值排序。还原各项的合计与生产单价可有口径差。"
        title_line(ws, ws.max_row+2, note + " 点击成品编码查看该行。", 10)
        header = ws.max_row+1
        ws.append(["成品", "直接下级物料" if child else "范围变化", "上月", "本月", "变动额", "环比",
                   "领用单价变动" if child else "还原材料变动", "每件用量变动" if child else "还原人工变动",
                   "完工仓" if child else "还原制费变动", "领料仓" if child else "还原委外变动"])
        for c in ws[header]:
            c.fill = PatternFill("solid", fgColor="23566C")
            c.font = Font(color="FFFFFF", bold=True)
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.row_dimensions[header].height = 33
        if not top:
            title_line(ws, ws.max_row+1, "没有两期可比且发生变动的记录。", 10)
        for index, r in top:
            metrics = [value(r, "difference", k) for k in list(fields)[1:3 if child else 5]]
            if child:
                metrics.extend([r["warehouse_code"],r["send_warehouse_code"]])
            ws.append([r["material_code"], r["child_code"] if child else ("工厂或仓有增减" if r["material_code"] in changed else "同厂仓范围"),
                       *(value(r,p,primary) for p in PERIODS), *metrics])
            for c in ws[ws.max_row]:
                if isinstance(c.value,str):
                    c.data_type = "s"
            jump(ws.cell(ws.max_row, 1), name, index)
            for c in ws[ws.max_row][2:]:
                c.number_format = '0.00%' if c.column == 6 else NUMBER
            ws.row_dimensions[ws.max_row].height = 22
    title_line(ws, ws.max_row+2, "上表按成品、工厂仓组合、直接领用组合分别计数，不相加。单期记录只说明该组合在另一期没有可用行。", 10)
    title_line(ws, ws.max_row+1, "还原材料与直接领用属于不同口径。暂算、缺字段及仓库变动请按明细复核，涨跌本身不代表核算错误。", 10)
    path.parent.mkdir(parents=True, exist_ok=True)
    from deliverables import save as save_book
    save_book(wb, path, stamp)
    write_outputs(result, path, stamp=stamp)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="用环比 JSON 离线生成工作簿")
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--stamp", help="报告日期 YYYYMMDD，默认取今天")
    args = parser.parse_args()
    if args.stamp and (len(args.stamp) != 8 or not args.stamp.isdigit()):
        parser.error("--stamp 需为 YYYYMMDD")
    if args.out.suffix.lower() != ".xlsx" or args.source.resolve() == args.out.resolve():
        parser.error("请指定独立的 .xlsx 文件")
    render(json.loads(args.source.read_text(encoding="utf-8")), args.out, stamp=args.stamp)
