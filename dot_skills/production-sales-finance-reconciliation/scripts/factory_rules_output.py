"""工厂财务规则 1–7 的确定性交付物：工作簿、核对报告与钉钉回复。"""
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
import csv
import json

from deliverables import (date_stamp, month_label, overview, save, sheet,
                          standard_xlsx, write_deliverables, workbook)
from reporting import NUMBER, Report, VERSION, decimal, display, status

SUBJECT = '1-7项核对'
RULE_NAMES = {1: "报工关联", 2: "完工量与实际还原", 3: "完工量与成本管理",
              4: "完工金额与实际还原", 5: "完工金额与成本管理", 6: "委外加工费",
              7: "倒冲领料量"}
SOURCE_LABELS = {"iom_finish": "业务完工", "finance_finish": "财务完工", "cost_root": "实际还原",
                 "produce_cost": "成本管理", "iom_take": "库存实发", "mes_take": "MES 申请",
                 "finance_outsourcing": "财务委外", "mes_report": "MES 报工关联"}
LEFT_RIGHT = {
    1: ("完工入库数量（主产品）", "MES 报工关联数量"),
    2: ("完工数量（业务/财务）", "实际成本还原 finish_num"),
    3: ("完工数量（业务/财务）", "生产成本管理 produce_num"),
    4: ("完工金额（IOM）", "实际成本还原 total_cost"),
    5: ("完工金额（IOM）", "生产成本管理 actual_produce_amount"),
    6: ("实际成本还原 outside_cost", "财务委外未税含运加工费"),
    7: ("库存实发 actual_num", "MES 申请 base_unit_apply_num"),
}
STATUS_LABEL = {"MATCH": "一致", "DIFF": "有差异", "REVIEW": "待核",
                "LEFT_ONLY": "仅左侧", "RIGHT_ONLY": "仅右侧"}
STATE_LABEL = {"OK": "一致", "NEEDS_REVIEW": "需复核", "NO_DATA": "无数据", "ERROR": "取数失败"}
NUMERIC_FIELDS = {"left_value", "right_value", "diff", "diff_2dp"}


def _dec(value):
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _int(value):
    if value in (None, ""):
        return None
    try:
        return int(Decimal(str(value)))
    except (InvalidOperation, ValueError):
        return value


def _read_csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def _filters(summary):
    return " ".join(k + " " + "、".join(summary[field]) for k, field in
                    (("工厂", "factory_codes"), ("仓库", "warehouse_codes"), ("物料", "material_codes"))
                    if summary.get(field))


def build_report(summary, directory):
    directory = Path(directory)
    report = Report(f"{summary['month']} 工厂财务核对",
                    f"{summary['start']} 至 {summary['end_exclusive']}（不含结束日）{_filters(summary)}。"
                    "按实际选中的规则列示。只合计可比组合，单边不补零。金额按原精度核对，分位差额另列。")
    if summary.get("connection_error"):
        report.add("数据库连接", "取数失败", note="无法完成取数，请检查只读连接。")
    for rule in summary.get("rules", []):
        num = rule["rule"]
        title = f"{num} {RULE_NAMES[num]}"
        if rule["state"] == "ERROR":
            report.add(title, "取数失败",
                       note=rule.get("error_type", "") + "，核查该规则的取数与处理记录", detail="summary.json")
            continue
        file = directory / f"rule{num}.csv"
        if not file.exists():
            report.add(title, "取数失败", note="缺少 " + file.name, detail="summary.json")
            continue
        counts = Counter(rule.get("counts", {}))
        rows = _read_csv(file)
        both = [r for r in rows if r["status"] in ("MATCH", "DIFF")]
        difference = [r for r in both if r["status"] == "DIFF"]
        state = status(len(both), counts["DIFF"], counts["REVIEW"] + counts["LEFT_ONLY"] + counts["RIGHT_ONLY"])
        basis = " / ".join("+".join(SOURCE_LABELS.get(k, k) for k in rule[f"{side}_sources"])
                           for side in ("left", "right"))
        note = f"可比 {len(both):,} 组，差异 {len(difference):,} 组"
        for key, label in (("LEFT_ONLY", "仅左侧"), ("RIGHT_ONLY", "仅右侧"), ("REVIEW", "待核")):
            if counts[key]:
                note += f"，{label} {counts[key]:,} 组"
        left = right = delta = None
        if num == 1:
            note += "。报工侧数量来自关联入库，仅核关联"
        elif both and num not in (4, 5, 6) and len({r["base_unit_code"] for r in both}) > 1:
            left = right = "多单位分组核对"
        elif both:
            left, right = (sum(decimal(r[col]) for r in both) for col in ("left_value", "right_value"))
            delta = left - right
        if num in (4, 5, 6) and difference:
            note += f"。其中按分仍有差异 {sum(decimal(r['diff_2dp']) != 0 for r in difference):,} 组"
        if difference:
            peak = max(difference, key=lambda r: abs(decimal(r["diff"])))
            note += (f"。最大单组差 {display(decimal(peak['diff']))}，"
                     f"{peak['factory_code']} {peak['warehouse_code']} {peak['material_code']}")
        elif state == "待核":
            first = next((r for r in rows if r["status"] != "MATCH"), None)
            if first:
                note += f"。先查 {first['material_code']} {first['link_id']}"
        report.add(title, state, basis, left, right, delta, note, file.name)
    return report


def _detail_columns(num):
    left_label, right_label = LEFT_RIGHT[num]
    return [
        ("factory_code", "工厂编码"), ("warehouse_code", "仓库编码"), ("material_code", "物料编码"),
        ("base_unit_code", "基本单位"), ("left_value", left_label), ("right_value", right_label),
        ("diff", "差额（左－右）"), ("diff_2dp", "差额（两位小数）"),
        ("left_rows", "左侧行数"), ("right_rows", "右侧行数"),
        ("order_id", "单据号"), ("link_id", "关联明细ID"),
        ("status", "结论"), ("issues", "差异或待核原因"),
    ]


def _detail_rows(rows, columns):
    result = []
    for row in rows:
        if (row.get("status") or "").strip() == "MATCH":
            continue
        values = []
        for field, _ in columns:
            value = row.get(field)
            if value == "":
                value = None
            if field in NUMERIC_FIELDS:
                value = _dec(value)
            elif field in ("left_rows", "right_rows"):
                value = _int(value)
            elif field == "status":
                value = STATUS_LABEL.get(str(value), value)
            values.append(value)
        result.append(values)
    return result


def _rule7_sheet(book, rows):
    counts = Counter((row.get("status") or "").strip() for row in rows)
    left_total = sum((_dec(r.get("left_value")) or Decimal(0) for r in rows), Decimal(0))
    right_total = sum((_dec(r.get("right_value")) or Decimal(0) for r in rows), Decimal(0))
    distribution = "，".join(f"{STATUS_LABEL.get(key, key)} {counts[key]:,} 组"
                             for key in ("MATCH", "DIFF", "LEFT_ONLY", "RIGHT_ONLY", "REVIEW") if counts[key])
    left_label, right_label = LEFT_RIGHT[7]
    body = [
        ["核对组合数", f"{len(rows):,} 组"],
        ["结论分布", distribution or "无记录"],
        [f"左侧合计（{left_label}）", display(left_total)],
        [f"右侧合计（{right_label}）", display(right_total)],
        ["差额（左－右）", display(left_total - right_total)],
        ["差异明细", f"差异 {counts['DIFF']:,} 组；逐组见同目录 rule7.csv、rule7_left.csv、rule7_right.csv"],
    ]
    sheet(book, "规则7说明", ["项目", "数值/状态"], body, formats={2: NUMBER})


def _notes_rows(summary, filters):
    rows = [
        ["账期", f"{summary.get('start')} 至 {summary.get('end_exclusive')}（不含结束日）"],
        ["范围", filters or "全部工厂、仓库、物料"],
    ]
    for rule in summary.get("rules", []):
        num = rule["rule"]
        if rule["state"] == "ERROR":
            rows.append([f"规则{num} {RULE_NAMES[num]}", f"取数失败；错误类型 {rule.get('error_type', '')}"])
            continue
        basis = " / ".join("+".join(SOURCE_LABELS.get(k, k) for k in rule.get(f"{side}_sources", []))
                           for side in ("left", "right"))
        counts = "，".join(f"{STATUS_LABEL.get(k, k)} {v:,}" for k, v in sorted(rule.get("counts", {}).items()))
        rows.append([f"规则{num} {RULE_NAMES[num]}",
                     f"{basis}；{counts or '无记录'}；状态 {STATE_LABEL.get(rule['state'], rule['state'])}"])
    rows.extend([
        ["数据文件", "ruleN.csv 为匹配结果，ruleN_left.csv / ruleN_right.csv 为两侧证据，核对摘要见 核对摘要.md。"],
        ["技能版本", VERSION],
    ])
    return rows


def render(summary_path, out_dir=None, stamp=None):
    summary_path = Path(summary_path)
    if summary_path.is_dir():
        directory, summary_file = summary_path, summary_path / "summary.json"
    else:
        directory, summary_file = summary_path.parent, summary_path
    summary = json.loads(summary_file.read_text(encoding="utf-8"))
    out = Path(out_dir) if out_dir else directory
    out.mkdir(parents=True, exist_ok=True)
    month = summary.get("month", "")
    final_stamp = date_stamp(summary.get("queried_at"), stamp)

    report = build_report(summary, directory)
    filters = _filters(summary)

    book = workbook()
    overview(book, report, extra=[
        ("核对范围", [
            f"账期：{summary.get('start')} 至 {summary.get('end_exclusive')}（不含结束日）",
            f"范围：{filters or '全部工厂、仓库、物料'}",
            f"数据文件：summary.json、ruleN.csv、ruleN_left.csv、ruleN_right.csv",
        ]),
    ])

    for rule in summary.get("rules", []):
        if rule.get("state") == "ERROR":
            continue
        num = rule["rule"]
        file = directory / f"rule{num}.csv"
        if not file.exists():
            continue
        rows = _read_csv(file)
        if num == 7:
            _rule7_sheet(book, rows)
            continue
        columns = _detail_columns(num)
        data = _detail_rows(rows, columns)
        formats = {index: NUMBER for index, (field, _) in enumerate(columns, 1)
                   if field in NUMERIC_FIELDS}
        sheet(book, f"规则{num}差异明细", [label for _, label in columns], data,
              formats=formats, status_col=13)

    sheet(book, "口径说明", ["项目", "说明"], _notes_rows(summary, filters))

    xlsx = out / standard_xlsx(month, SUBJECT, final_stamp)
    save(book, xlsx)

    sections = [("执行规则", [
        f"- 规则{rule['rule']} {RULE_NAMES[rule['rule']]}：{STATE_LABEL.get(rule['state'], rule['state'])}"
        for rule in summary.get("rules", [])
    ])] if summary.get("rules") else []
    meta = [
        ("核算月份", month_label(month)),
        ("账期", f"{summary.get('start')} 至 {summary.get('end_exclusive')}（不含结束日）"),
        ("范围", filters or "全部工厂、仓库、物料"),
        ("数据文件", "summary.json、ruleN.csv、ruleN_left.csv、ruleN_right.csv"),
    ]
    write_deliverables(out, month, SUBJECT, report, stamp=final_stamp, tab="核对总览",
                       meta=meta, sections=sections,
                       notes=["本报告由技能内置脚本按 summary.json 与 ruleN.csv 自动生成。",
                              "差异明细与两侧证据保留在同目录 ruleN.csv、ruleN_left.csv、ruleN_right.csv；全程只读。"])
    return {"xlsx": str(xlsx), "report": str(out / "核对报告.md"),
            "reply": str(out / "钉钉回复.txt"), "stamp": final_stamp,
            "month": month, "sheets": list(book.sheetnames)}
